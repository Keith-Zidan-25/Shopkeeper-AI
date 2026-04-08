"""
agents/negotiator.py — Trade Negotiator Agent

Takes the aggregated state from the Sentry and Scout and produces
a set of draft communications (supplier orders, customer promotions,
patient refill reminders). Filters output based on the query intents
so only relevant drafts are generated. All drafts require HITL confirmation.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.utils.logger import agent_log, span
from src.utils import data_engine as de

AGENT_NAME   = "TradeNegotiator"
SHOP_NAME    = os.getenv("SHOP_NAME", "My Corner Store")
OWNER_PHONE  = os.getenv("SHOP_OWNER_PHONE", "")


class TradeNegotiatorAgent:
    """
    Produces a recovery plan as a list of drafted actions.
    Each action requires explicit owner confirmation (HITL).
    """

    # ── Intent → Negotiator task mapping ────────────────────────────────────
    _INTENT_TASKS = {
        "STOCK_CHECK":   {"restock"},
        "EXPIRY_CHECK":  set(),
        "REFILL_CHECK":  {"refills"},
        "TREND_CHECK":   set(),
        "WEATHER_INTEL": {"promotions"},
        "MARKET_INTEL":  set(),
        "FULL_REVIEW":   {"restock", "promotions", "refills"},
    }

    def run(
        self,
        sentry_report: dict,
        scout_report: dict,
        intents: set[str] | None = None,
    ) -> dict[str, Any]:
        """
        Build the action plan from combined intelligence reports.

        Args:
            sentry_report: Output of InventorySentryAgent.run()
            scout_report:  Output of NeighborhoodScoutAgent.run()
            intents:       Set of query intents (e.g. {"STOCK_CHECK"}).
                           If None, defaults to FULL_REVIEW (all tasks).

        Returns:
            {
              "restock_orders":   [...],
              "promotions":       [...],
              "refill_reminders": [...],
              "action_plan":      str,
            }
        """
        with span("agent.negotiator.run"):
            # Determine which draft types to produce
            if intents is None:
                intents = {"FULL_REVIEW"}

            active_tasks: set[str] = set()
            for intent in intents:
                active_tasks |= self._INTENT_TASKS.get(intent, set())

            agent_log(AGENT_NAME,
                      f"📋 Building action plan — intents={intents}, "
                      f"active tasks={active_tasks or 'info-only'}")

            restock: list[dict] = []
            promos:  list[dict] = []
            refills: list[dict] = []

            if "restock" in active_tasks:
                restock = self._draft_restock_orders(sentry_report, scout_report)
            else:
                agent_log(AGENT_NAME, "⏭️  Restock drafts skipped (not in intent)")

            if "promotions" in active_tasks:
                promos = self._draft_promotions(sentry_report, scout_report)
            else:
                agent_log(AGENT_NAME, "⏭️  Promotion drafts skipped (not in intent)")

            if "refills" in active_tasks:
                refills = self._draft_refill_reminders(sentry_report)
            else:
                agent_log(AGENT_NAME, "⏭️  Refill drafts skipped (not in intent)")

            plan = self._build_action_plan(restock, promos, refills)

            agent_log(AGENT_NAME,
                      f"✅ Plan ready: {len(restock)} restock, "
                      f"{len(promos)} promo, {len(refills)} refill draft(s).")
            return {
                "restock_orders":   restock,
                "promotions":       promos,
                "refill_reminders": refills,
                "action_plan":      plan,
            }

    # ── Restock Orders ────────────────────────────────────────────────────────
    def _draft_restock_orders(
        self,
        sentry_report: dict,
        scout_report: dict,
    ) -> list[dict]:
        drafts: list[dict] = []
        # Collect items needing restock
        items_to_restock: list[dict] = []

        for item in sentry_report.get("stock_outs", []):
            items_to_restock.append({
                "sku":      item["sku"],
                "name":     item["name"],
                "category": item["category"],
                "quantity": item["max_stock"] - item["current_stock"],
                "unit":     "units",
                "priority": "HIGH",
                "reason":   "Low stock",
            })

        # Additional urgent restocks from Scout triggers
        for trigger in scout_report.get("action_triggers", []):
            if trigger.get("action") == "RESTOCK":
                sku = trigger.get("sku")
                if sku and not any(i["sku"] == sku for i in items_to_restock):
                    items_to_restock.append({
                        "sku":      sku,
                        "name":     trigger.get("name", sku),
                        "category": trigger.get("category", ""),
                        "quantity": 20,  # default surge quantity
                        "unit":     "units",
                        "priority": trigger.get("priority", "MEDIUM"),
                        "reason":   trigger.get("reason", ""),
                    })

        # Group by distributor and draft one order per distributor
        by_distributor: dict[str, list] = {}
        for item in items_to_restock:
            dist = de.get_distributor_for_category(item["category"])
            if not dist:
                dist = {"name": "Your Distributor", "phone": "", "distributor_id": "UNKNOWN"}
            key = dist["distributor_id"]
            by_distributor.setdefault(key, {"distributor": dist, "items": []})
            by_distributor[key]["items"].append(item)

        delivery_date = (date.today() + timedelta(days=1)).isoformat()
        for key, group in by_distributor.items():
            dist  = group["distributor"]
            items = group["items"]
            item_lines = "\n".join(
                f"  • {i['name']}: {i['quantity']} {i['unit']}" for i in items
            )
            body = (
                f"Hi {dist['name']},\n\n"
                f"This is *{SHOP_NAME}*. We need the following items by *{delivery_date}*:\n\n"
                f"{item_lines}\n\n"
                f"Please confirm availability and best rate. Thank you! 🙏"
            )
            drafts.append({
                "type":             "RESTOCK_ORDER",
                "distributor_name": dist["name"],
                "distributor_phone": dist.get("phone", ""),
                "items":            items,
                "delivery_date":    delivery_date,
                "draft_message":    body,
                "channel":          "whatsapp",
                "requires_approval": True,
            })

        return drafts

    # ── Promotional Drafts ────────────────────────────────────────────────────
    def _draft_promotions(
        self,
        sentry_report: dict,
        scout_report: dict,
    ) -> list[dict]:
        drafts: list[dict] = []

        # Flash sales for slow-movers
        for item in sentry_report.get("slow_movers", [])[:3]:
            discount = 15
            body = (
                f"🛒 *Flash Sale at {SHOP_NAME}!*\n\n"
                f"Get *{discount}% off* on {item['name']} — today only.\n"
                f"Limited stock! Visit us or call {OWNER_PHONE or 'us'} to reserve. 🎉"
            )
            drafts.append({
                "type":             "FLASH_SALE",
                "sku":              item["sku"],
                "item_name":        item["name"],
                "discount_pct":     discount,
                "target":           "loyalty_customers",
                "draft_message":    body,
                "channel":          "whatsapp",
                "requires_approval": True,
            })

        # Weather-driven promotions
        weather_alerts = scout_report.get("weather_alert", {}).get("alerts", [])
        for alert in weather_alerts:
            from src.agents.scout import WEATHER_DEMAND_MAP
            mapping = WEATHER_DEMAND_MAP.get(alert.get("type", ""), {})
            promos  = mapping.get("suggested_promos", [])
            for promo_item in promos[:2]:
                emoji_map = {
                    "HEATWAVE":   "☀️🥵",
                    "HEAVY_RAIN": "⛈️☔",
                    "COLD":       "🥶🧥",
                }
                emoji = emoji_map.get(alert.get("type", ""), "🌤️")
                event_name = alert.get("type", "").replace("_", " ").title()
                body = (
                    f"{emoji} *{event_name} Alert!*\n\n"
                    f"Stock up on *{promo_item}* at {SHOP_NAME} — special offer today!\n"
                    f"Visit us or call {OWNER_PHONE or 'us'}."
                )
                drafts.append({
                    "type":             "WEATHER_PROMO",
                    "weather_event":    alert.get("type"),
                    "item_name":        promo_item,
                    "target":           "loyalty_customers",
                    "draft_message":    body,
                    "channel":          "whatsapp",
                    "requires_approval": True,
                })

        # Event-based promotions
        for trigger in scout_report.get("action_triggers", []):
            if trigger.get("action") == "PROMOTION":
                item = trigger.get("item", "")
                reason = trigger.get("reason", "")
                body = (
                    f"🎉 *Special Offer at {SHOP_NAME}!*\n\n"
                    f"Get great deals on *{item}* today!\n"
                    f"Reason: {reason}\n"
                    f"Call {OWNER_PHONE or 'us'} or visit us now."
                )
                drafts.append({
                    "type":             "EVENT_PROMO",
                    "item_name":        item,
                    "reason":           reason,
                    "draft_message":    body,
                    "channel":          "whatsapp",
                    "requires_approval": True,
                })

        return drafts

    # ── Refill Reminders ──────────────────────────────────────────────────────
    def _draft_refill_reminders(self, sentry_report: dict) -> list[dict]:
        drafts: list[dict] = []
        for patient in sentry_report.get("patients_due_refill", []):
            body = (
                f"Hi {patient['name']} 👋,\n\n"
                f"Your prescription for *{patient['medicine_name']}* is due for a refill "
                f"(~{max(0, int(patient.get('days_remaining', 0)))} day(s) remaining).\n"
                f"Visit *{SHOP_NAME}* or call {OWNER_PHONE or 'us'} to reorder. "
                f"Stay healthy! 💊"
            )
            drafts.append({
                "type":             "REFILL_REMINDER",
                "patient_name":     patient["name"],
                "patient_phone":    patient["phone"],
                "medicine":         patient["medicine_name"],
                "days_remaining":   patient.get("days_remaining", 0),
                "draft_message":    body,
                "channel":          "whatsapp",
                "requires_approval": True,
            })
        return drafts

    # ── Human-Readable Action Plan ────────────────────────────────────────────
    @staticmethod
    def _build_action_plan(restock, promos, refills) -> str:
        lines = ["=" * 60, "📋  SHOPKEEP AI — TODAY'S ACTION PLAN", "=" * 60, ""]

        if restock:
            lines.append("🚚  RESTOCK ORDERS")
            for i, r in enumerate(restock, 1):
                items_str = ", ".join(f"{x['name']} ×{x['quantity']}" for x in r["items"])
                lines.append(f"  {i}. {r['distributor_name']} — {items_str}")
                lines.append(f"     Delivery needed by: {r['delivery_date']}")
            lines.append("")

        if promos:
            lines.append("📢  PROMOTIONS")
            for i, p in enumerate(promos, 1):
                lines.append(f"  {i}. [{p['type']}] {p['item_name']}"
                             f"{' — ' + str(p.get('discount_pct','')) + '% off' if p.get('discount_pct') else ''}")
            lines.append("")

        if refills:
            lines.append("💊  PATIENT REFILL REMINDERS")
            for i, r in enumerate(refills, 1):
                lines.append(f"  {i}. {r['patient_name']} — {r['medicine']}")
            lines.append("")

        if not (restock or promos or refills):
            lines.append("✅  No actions required today. Shop is running smoothly!")

        lines.append("─" * 60)
        lines.append("⚠️   All messages require your approval before sending.")
        return "\n".join(lines)


# ── ADK-compatible tool function ──────────────────────────────────────────────
def run_trade_negotiator(
    sentry_report_json: str,
    scout_report_json: str,
) -> str:
    """ADK tool wrapper. Returns JSON string of the full negotiator output."""
    sentry_report = json.loads(sentry_report_json)
    scout_report  = json.loads(scout_report_json)
    agent = TradeNegotiatorAgent()
    result = agent.run(sentry_report, scout_report)
    return json.dumps(result, default=str, indent=2)