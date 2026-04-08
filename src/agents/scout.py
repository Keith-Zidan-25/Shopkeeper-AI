"""
agents/scout.py — Neighborhood Scout Agent

Provides competitive and contextual intelligence:
  • Weather alerts with demand-surge predictions
  • Local events that affect foot traffic
  • Competitor pricing for top-selling SKUs
  • Correlative demand forecasting
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.utils.logger import agent_log, span
from src.utils import data_engine as de

AGENT_NAME = "NeighborhoodScout"

# Weather → product category impact mapping
WEATHER_DEMAND_MAP = {
    "HEATWAVE": {
        "Beverage": 1.8,
        "Snack":    1.3,
        "Hygiene":  1.2,
        "suggested_promos": ["cold drinks", "ORS sachets", "ice cream (if stocked)"],
    },
    "HEAVY_RAIN": {
        "Seasonal":  2.0,   # umbrellas
        "Grocery":   1.4,   # people stock up
        "Beverage":  0.8,   # cold drinks drop
        "suggested_promos": ["umbrellas", "hot beverages", "instant noodles"],
    },
    "COLD": {
        "Medicine":  1.5,   # cough/cold medicines
        "Beverage":  0.7,
        "suggested_promos": ["warm beverages", "cough syrup", "blankets (if stocked)"],
    },
}

# Event → category demand multipliers
EVENT_DEMAND_MAP = {
    "cricket": {"Beverage": 1.6, "Snack": 1.8, "Medicine": 1.1},
    "ipl":     {"Beverage": 1.7, "Snack": 2.0},
    "festival":{"Grocery": 1.5, "Snack": 1.6, "Hygiene": 1.3},
    "holiday": {"Snack": 1.4, "Grocery": 1.3, "Stationery": 0.8},
}


class NeighborhoodScoutAgent:
    """Pure-Python scout. Can be wrapped by ADK as a sub-agent."""

    def __init__(
        self,
        location: str = "Mumbai",
        forecast_days: int = 3,
    ):
        self.location      = location
        self.forecast_days = forecast_days

    # ── Main entry point ──────────────────────────────────────────────────────
    def run(self, sentry_report: dict | None = None) -> dict[str, Any]:
        """
        Gather market intelligence and optionally correlate with sentry data.

        Args:
            sentry_report: Output of InventorySentryAgent.run() for correlation.

        Returns:
            {
              "weather_alert":      {...},
              "local_events":       [...],
              "competitor_prices":  {...},
              "demand_forecast":    [...],
              "action_triggers":    [...],
            }
        """
        with span("agent.scout.run"):
            agent_log(AGENT_NAME, "🌍 Starting market intelligence scan …")

            weather   = self._get_weather()
            events    = self._get_events()
            prices    = self._get_competitor_prices()
            forecast  = self._build_demand_forecast(weather, events, sentry_report)
            triggers  = self._derive_action_triggers(forecast, weather, sentry_report)

            agent_log(AGENT_NAME,
                      f"✅ Scout complete. {len(triggers)} action trigger(s) identified.")
            return {
                "weather_alert":     weather,
                "local_events":      events,
                "competitor_prices": prices,
                "demand_forecast":   forecast,
                "action_triggers":   triggers,
            }

    # ── Sub-tasks ─────────────────────────────────────────────────────────────
    def _get_weather(self) -> dict:
        """Fetch weather from the market MCP server (direct call for now)."""
        
        with span("scout.get_weather"):
            try:
                from src.mcp_servers.market_server import get_weather_forecast
                
                result = get_weather_forecast(days=self.forecast_days)
                agent_log(AGENT_NAME,
                          f"Weather: {result.get('current', {}).get('condition', '?')} "
                          f"— {len(result.get('alerts', []))} alert(s)")
                
                return result
            except Exception as exc:
                agent_log(AGENT_NAME, f"Weather fetch failed: {exc}", "warning")
                return {"alerts": [], "forecast": [], "current": {}}

    def _get_events(self) -> list:
        """Fetch local events."""
        
        with span("scout.get_events"):
            try:
                from src.mcp_servers.market_server import search_local_events
                
                result = search_local_events(location=self.location)
                events = result.get("events", result.get("raw_snippets", []))
                
                agent_log(AGENT_NAME, f"Local events found: {len(events)}")
                return events
            except Exception as exc:
                agent_log(AGENT_NAME, f"Events fetch failed: {exc}", "warning")
                return []

    def _get_competitor_prices(self) -> dict:
        """Get competitor prices for top-10 sellers."""
        
        with span("scout.get_competitor_prices"):
            try:
                top = de.get_top_sellers(n=5, days=30)
                product_names = [i["name"] for i in top]
                
                from src.mcp_servers.market_server import search_competitor_prices
                
                result = search_competitor_prices(product_names=product_names)
                agent_log(AGENT_NAME,
                          f"Competitor prices fetched for {len(product_names)} products")
                
                return result.get("prices", {})
            except Exception as exc:
                agent_log(AGENT_NAME, f"Competitor prices failed: {exc}", "warning")
                return {}

    def _build_demand_forecast(
        self,
        weather: dict,
        events: list,
        sentry_report: dict | None,
    ) -> list[dict]:
        """
        Correlate weather & events with current stock to build a demand forecast.
        """
        forecasts: list[dict] = []

        # ── Weather-driven forecasts ──────────────────────────────────────────
        for alert in weather.get("alerts", []):
            alert_type = alert.get("type", "")
            mapping    = WEATHER_DEMAND_MAP.get(alert_type, {})
            
            for category, multiplier in mapping.items():
                
                if category == "suggested_promos":
                    continue
                
                forecasts.append({
                    "trigger":    f"Weather: {alert_type}",
                    "date":       alert.get("date", ""),
                    "category":   category,
                    "multiplier": multiplier,
                    "note":       f"{alert_type} on {alert.get('date')} → "
                                  f"{category} demand ×{multiplier}",
                    "promos":     mapping.get("suggested_promos", []),
                })

        # ── Event-driven forecasts ────────────────────────────────────────────
        for event in events:
            ev_name = (event.get("name", "") if isinstance(event, dict) else str(event)).lower()
            
            for keyword, cat_map in EVENT_DEMAND_MAP.items():
                if keyword in ev_name:
                    for category, multiplier in cat_map.items():
                        forecasts.append({
                            "trigger":    f"Event: {event.get('name', keyword) if isinstance(event, dict) else keyword}",
                            "category":   category,
                            "multiplier": multiplier,
                            "note":       f"'{keyword}' event → {category} demand ×{multiplier}",
                        })

        # ── Stock-hours analysis ──────────────────────────────────────────────
        if sentry_report:
            stock_outs = sentry_report.get("stock_outs", [])
            
            for item in stock_outs[:5]:
                sku = item.get("sku", "")
                avg_daily = de.get_top_sellers(n=50, days=30)
                sku_data  = next((x for x in avg_daily if x["sku"] == sku), None)
                
                if sku_data:
                    demand_per_hour = sku_data["units_sold"] / (30 * 12)  # 12h shop day
                    hours = de.get_stock_hours_remaining(sku, demand_per_hour)
                    forecasts.append({
                        "trigger":   "Low Stock + Demand",
                        "sku":       sku,
                        "name":      item.get("name", ""),
                        "category":  item.get("category", ""),
                        "hours_remaining": hours,
                        "urgency":   "CRITICAL" if hours < 4 else "HIGH" if hours < 12 else "MEDIUM",
                        "note":      f"'{item.get('name')}' has ~{hours}h of stock left",
                    })

        return forecasts

    def _derive_action_triggers(
        self,
        forecast: list,
        weather: dict,
        sentry_report: dict | None,
    ) -> list[dict]:
        """Translate forecast into concrete, prioritised action items."""
        triggers = []

        # Restock triggers from urgency
        seen_skus: set = set()
        for f in forecast:
            
            if f.get("urgency") in ("CRITICAL", "HIGH") and f.get("sku") not in seen_skus:
                seen_skus.add(f["sku"])
                triggers.append({
                    "action":   "RESTOCK",
                    "priority": f["urgency"],
                    "sku":      f.get("sku"),
                    "name":     f.get("name"),
                    "category": f.get("category"),
                    "reason":   f.get("note"),
                })

        # Promotion triggers from weather
        for alert in weather.get("alerts", []):
            mapping = WEATHER_DEMAND_MAP.get(alert.get("type", ""), {})
            promos  = mapping.get("suggested_promos", [])
            
            for promo_item in promos:
                triggers.append({
                    "action":   "PROMOTION",
                    "priority": "HIGH",
                    "item":     promo_item,
                    "reason":   f"{alert.get('type')} on {alert.get('date')}",
                    "channel":  "whatsapp",
                })

        # Slow-mover flash-sale triggers
        if sentry_report:
            for item in sentry_report.get("slow_movers", [])[:3]:
                triggers.append({
                    "action":   "FLASH_SALE",
                    "priority": "MEDIUM",
                    "sku":      item.get("sku"),
                    "name":     item.get("name"),
                    "reason":   f"No sales in last 10 days — clear stock before expiry",
                    "discount": 15,
                })

        return triggers


# ── ADK-compatible tool function ──────────────────────────────────────────────
def run_neighborhood_scout(
    location: str = "Mumbai",
    sentry_report_json: str = "{}",
) -> str:
    """
    ADK tool wrapper. Returns JSON string of the full scout report.
    """
    sentry_report = json.loads(sentry_report_json) if sentry_report_json else {}
    agent = NeighborhoodScoutAgent(location=location)
    result = agent.run(sentry_report=sentry_report)
    return json.dumps(result, default=str, indent=2)