"""
agents/sentry.py — Inventory Sentry Agent

Monitors the shop's stock vitals: expiry, low stock, slow movers,
and sales trends. Reports a structured JSON state to the Orchestrator.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.utils.logger import agent_log, span
from src.utils import data_engine as de

AGENT_NAME = "InventorySentry"


class InventorySentryAgent:
    """
    Pure-Python sentry that can be used standalone or wrapped by ADK.
    When using Google ADK, pass the returned data as tool output.
    """

    def __init__(self, expiry_warning_days: int = 30, slow_mover_days: int = 10):
        self.expiry_warning_days = expiry_warning_days
        self.slow_mover_days     = slow_mover_days

    # ── Main entry point ──────────────────────────────────────────────────────
    def run(self) -> dict[str, Any]:
        """
        Collect all inventory vitals and return a structured report.

        Returns:
            {
              "expiring":    {"critical": [...], "warning": [...]},
              "stock_outs":  [...],
              "slow_movers": [...],
              "trends":      [...],
              "patients_due_refill": [...],
              "summary":     str,
            }
        """
        with span("agent.sentry.run"):
            agent_log(AGENT_NAME, "🔍 Starting inventory scan …")

            expiring    = self._check_expiry()
            stock_outs  = self._check_stock_outs()
            slow_movers = self._check_slow_movers()
            trends      = self._check_trends()
            patients    = self._check_patients()

            summary = self._build_summary(expiring, stock_outs, slow_movers, trends, patients)
            agent_log(AGENT_NAME, f"✅ Scan complete. {summary}")

            return {
                "expiring":            expiring,
                "stock_outs":          stock_outs,
                "slow_movers":         slow_movers,
                "trends":              trends,
                "patients_due_refill": patients,
                "summary":             summary,
            }

    # ── Sub-tasks ─────────────────────────────────────────────────────────────
    def _check_expiry(self) -> dict:
        with span("sentry.check_expiry"):
            items    = de.get_expiring_items(self.expiry_warning_days)
            critical = [i for i in items if i["days_to_expiry"] <= 7]
            warning  = [i for i in items if 7 < i["days_to_expiry"] <= self.expiry_warning_days]
            agent_log(AGENT_NAME,
                      f"Expiry — critical: {len(critical)}, warning: {len(warning)}")
            return {"critical": critical, "warning": warning}

    def _check_stock_outs(self) -> list:
        with span("sentry.check_stock_outs"):
            items = de.get_low_stock_items()
            agent_log(AGENT_NAME, f"Low-stock items: {len(items)}")
            return items

    def _check_slow_movers(self) -> list:
        with span("sentry.check_slow_movers"):
            items = de.get_slow_movers(self.slow_mover_days)
            agent_log(AGENT_NAME, f"Slow movers ({self.slow_mover_days}d): {len(items)}")
            return items

    def _check_trends(self) -> list:
        with span("sentry.check_trends"):
            raw = de.get_day_of_week_trends()
            # Filter only notable spikes (avg > 2x overall mean for that category)
            import statistics
            category_means: dict[str, float] = {}
            for row in raw:
                cat = row["category"]
                category_means.setdefault(cat, []).append(row["avg_daily_units"])  # type: ignore

            notable = []
            for row in raw:
                cat   = row["category"]
                vals  = category_means[cat]
                mean  = statistics.mean(vals) if vals else 0
                if mean > 0 and row["avg_daily_units"] >= mean * 1.4:
                    notable.append({
                        "category":      cat,
                        "day":           row["day_of_week"],
                        "avg_units":     row["avg_daily_units"],
                        "vs_weekly_avg": round(row["avg_daily_units"] / mean, 2),
                    })
            agent_log(AGENT_NAME, f"Notable trends detected: {len(notable)}")
            return notable

    def _check_patients(self) -> list:
        with span("sentry.check_patients"):
            patients = de.get_patients_due_for_refill(buffer_days=5)
            agent_log(AGENT_NAME, f"Patients due for refill: {len(patients)}")
            return patients

    # ── Summary ───────────────────────────────────────────────────────────────
    @staticmethod
    def _build_summary(expiring, stock_outs, slow_movers, trends, patients) -> str:
        parts = []
        n_crit = len(expiring.get("critical", []))
        n_warn = len(expiring.get("warning", []))
        if n_crit:
            parts.append(f"⚠️  {n_crit} batch(es) expiring within 7 days")
        if n_warn:
            parts.append(f"📅 {n_warn} batch(es) expiring within 30 days")
        if stock_outs:
            names = ", ".join(i["name"] for i in stock_outs[:3])
            parts.append(f"📉 Low stock: {names}{'…' if len(stock_outs) > 3 else ''}")
        if slow_movers:
            names = ", ".join(i["name"] for i in slow_movers[:3])
            parts.append(f"🐌 Slow movers: {names}")
        if trends:
            t = trends[0]
            parts.append(
                f"📈 Trend: {t['category']} sells {t['vs_weekly_avg']}× more on {t['day']}"
            )
        if patients:
            parts.append(f"💊 {len(patients)} patient(s) due for medication refill")
        return " | ".join(parts) if parts else "✅ All inventory looks healthy."


# ── ADK-compatible tool function ──────────────────────────────────────────────
def run_inventory_sentry(
    expiry_warning_days: int = 30,
    slow_mover_days: int = 10,
) -> str:
    """
    ADK tool wrapper. Returns JSON string of the full sentry report.
    Register this function as a tool on the Orchestrator or Sentry agent.
    """
    agent = InventorySentryAgent(
        expiry_warning_days=expiry_warning_days,
        slow_mover_days=slow_mover_days,
    )
    result = agent.run()
    return json.dumps(result, default=str, indent=2)