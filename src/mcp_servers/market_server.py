"""
mcp_servers/market_server.py — Search & Weather MCP Server

Provides the Neighborhood Scout with:
  • Current weather and 3-day forecast
  • Competitor pricing via web search
  • Local event detection
"""
from __future__ import annotations

import json
import os
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fastmcp import FastMCP
from src.utils.logger import log, span

mcp = FastMCP("market-mcp-server")

OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY", "")
SERPER_API_KEY      = os.getenv("SERPER_API_KEY", "")
SHOP_LAT            = float(os.getenv("SHOP_LOCATION_LAT", "19.0760"))
SHOP_LNG            = float(os.getenv("SHOP_LOCATION_LNG", "72.8777"))


# ── Weather ───────────────────────────────────────────────────────────────────
@mcp.tool()
def get_weather_forecast(days: int = 3) -> dict:
    """
    Fetch the current weather and N-day forecast for the shop's location.
    Returns structured alert data including heatwave, rain, and storm flags.

    Args:
        days: Number of forecast days (1–5, default 3).

    Returns:
        Dict with 'current', 'forecast', and 'alerts' keys.
    """
    with span("tool.get_weather_forecast", days=days):
        if not OPENWEATHER_API_KEY:
            log.warning("[market-mcp] No OpenWeather API key; returning mock data")
            return _mock_weather()

        try:
            url = "https://api.openweathermap.org/data/2.5/forecast"
            params = {
                "lat": SHOP_LAT, "lon": SHOP_LNG,
                "appid": OPENWEATHER_API_KEY,
                "units": "metric", "cnt": days * 8,  # 3h intervals
            }
            resp = httpx.get(url, params=params, timeout=10)
            resp.raise_for_status()
            raw = resp.json()
            return _parse_weather(raw, days)
        except Exception as exc:
            log.warning(f"[market-mcp] Weather API error: {exc}; returning mock")
            return _mock_weather()


def _parse_weather(raw: dict, days: int) -> dict:
    city = raw.get("city", {}).get("name", "Unknown")
    items = raw.get("list", [])

    # Daily summaries
    daily: dict[str, dict] = {}
    for item in items:
        d = item["dt_txt"][:10]
        if d not in daily:
            daily[d] = {"temps": [], "weather": [], "rain_mm": 0.0}
        daily[d]["temps"].append(item["main"]["temp"])
        daily[d]["weather"].append(item["weather"][0]["main"])
        daily[d]["rain_mm"] += item.get("rain", {}).get("3h", 0.0)

    forecast = []
    for d, data in list(daily.items())[:days]:
        forecast.append({
            "date": d,
            "min_temp": round(min(data["temps"]), 1),
            "max_temp": round(max(data["temps"]), 1),
            "condition": max(set(data["weather"]), key=data["weather"].count),
            "rain_mm": round(data["rain_mm"], 1),
        })

    # Generate alerts
    alerts = []
    for f in forecast:
        if f["max_temp"] >= 40:
            alerts.append({"type": "HEATWAVE", "date": f["date"], "temp": f["max_temp"]})
        if f["rain_mm"] >= 10:
            alerts.append({"type": "HEAVY_RAIN", "date": f["date"], "mm": f["rain_mm"]})

    return {
        "city": city,
        "current": forecast[0] if forecast else {},
        "forecast": forecast,
        "alerts": alerts,
    }


def _mock_weather() -> dict:
    """Return mock weather data for offline / no-key development."""
    return {
        "city": "Mumbai",
        "current": {"date": "2026-04-08", "min_temp": 28, "max_temp": 38,
                    "condition": "Clear", "rain_mm": 0},
        "forecast": [
            {"date": "2026-04-08", "min_temp": 28, "max_temp": 38, "condition": "Clear",  "rain_mm": 0},
            {"date": "2026-04-09", "min_temp": 27, "max_temp": 41, "condition": "Clear",  "rain_mm": 0},
            {"date": "2026-04-10", "min_temp": 25, "max_temp": 32, "condition": "Rain",   "rain_mm": 22},
        ],
        "alerts": [
            {"type": "HEATWAVE",   "date": "2026-04-09", "temp": 41},
            {"type": "HEAVY_RAIN", "date": "2026-04-10", "mm": 22},
        ],
    }


# ── Competitor Pricing ────────────────────────────────────────────────────────
@mcp.tool()
def search_competitor_prices(product_names: list[str]) -> dict:
    """
    Search online delivery apps and nearby stores for the price of given products.
    Uses Serper.dev Google Search API.

    Args:
        product_names: List of product names to search (max 5 for speed).

    Returns:
        Dict mapping product name to a list of {source, price, unit} results.
    """
    with span("tool.search_competitor_prices", count=len(product_names)):
        results: dict[str, list] = {}

        if not SERPER_API_KEY:
            log.warning("[market-mcp] No Serper API key; returning mock prices")
            for name in product_names:
                results[name] = _mock_price(name)
            return {"prices": results}

        for name in product_names[:5]:
            try:
                query = f"{name} price BigBasket OR Blinkit OR JioMart"
                resp = httpx.post(
                    "https://google.serper.dev/shopping",
                    headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
                    json={"q": query, "num": 3},
                    timeout=10,
                )
                resp.raise_for_status()
                data = resp.json()
                shopping = data.get("shopping", [])
                results[name] = [
                    {"source": item.get("source", "Unknown"),
                     "price": item.get("price", "N/A"),
                     "link":  item.get("link", "")}
                    for item in shopping[:3]
                ]
            except Exception as exc:
                log.warning(f"[market-mcp] Price search error for '{name}': {exc}")
                results[name] = _mock_price(name)

        return {"prices": results}


def _mock_price(name: str) -> list[dict]:
    import random
    base = random.randint(20, 200)
    return [
        {"source": "BigBasket",  "price": f"₹{base}",     "link": ""},
        {"source": "Blinkit",    "price": f"₹{base + 5}", "link": ""},
        {"source": "JioMart",    "price": f"₹{base - 3}", "link": ""},
    ]


# ── Local Events ─────────────────────────────────────────────────────────────
@mcp.tool()
def search_local_events(location: str = "Mumbai", days_ahead: int = 3) -> dict:
    """
    Search for local events (cricket, festivals, holidays) that could affect
    foot traffic and demand patterns.

    Args:
        location:   City or neighbourhood to search (default: shop location).
        days_ahead: How many days forward to look (default 3).

    Returns:
        Dict with 'events' list, each having name, date, expected_impact.
    """
    with span("tool.search_local_events", location=location):
        if not SERPER_API_KEY:
            log.warning("[market-mcp] No Serper API key; returning mock events")
            return _mock_events()

        try:
            query = f"events festivals cricket matches {location} next {days_ahead} days"
            resp = httpx.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
                json={"q": query, "num": 5},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            snippets = [r.get("snippet", "") for r in data.get("organic", [])[:5]]
            # Let the Scout agent interpret the snippets; return raw for now
            return {"raw_snippets": snippets, "query": query}
        except Exception as exc:
            log.warning(f"[market-mcp] Events search error: {exc}")
            return _mock_events()


def _mock_events() -> dict:
    return {
        "events": [
            {"name": "IPL Match: Mumbai Indians vs CSK",
             "date": "2026-04-09",
             "expected_impact": "HIGH — expect 40% spike in cold drinks & snacks from 18:00"},
            {"name": "School Half-Term Holiday",
             "date": "2026-04-10",
             "expected_impact": "MEDIUM — higher foot traffic for biscuits, juice, stationery"},
        ]
    }


if __name__ == "__main__":
    mcp.run()