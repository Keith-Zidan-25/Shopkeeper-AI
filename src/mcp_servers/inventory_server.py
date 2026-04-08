"""
mcp_servers/inventory_server.py — POS / SQL MCP Server

Exposes the local shop database as standardised MCP tools that any
ADK agent can call. Uses FastMCP to turn plain Python functions into
MCP-compliant tool definitions automatically.
"""
from __future__ import annotations

import sys
import os

# Allow imports from project root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fastmcp import FastMCP
from src.utils import data_engine as de
from src.utils.logger import log, span

mcp = FastMCP("pos-mcp-server")


@mcp.tool()
def get_expiring_items(days: int = 30) -> dict:
    """
    Return all inventory batches expiring within the given number of days.
    Useful for planning promotions or early re-orders to avoid dead stock.

    Args:
        days: Look-ahead window in days (default 30).

    Returns:
        Dict with 'critical' (≤7 days) and 'warning' (8-30 days) lists.
    """
    with span("tool.get_expiring_items", days=days):
        items = de.get_expiring_items(days)
        critical = [i for i in items if i["days_to_expiry"] <= 7]
        warning   = [i for i in items if 7 < i["days_to_expiry"] <= days]
        log.info(f"[pos-mcp] Expiring items: {len(critical)} critical, {len(warning)} warning")
        return {"critical": critical, "warning": warning, "total": len(items)}


@mcp.tool()
def get_low_stock_items() -> dict:
    """
    Return all products whose current stock is at or below the reorder point.
    Triggers the Trade Negotiator to draft a supplier order.

    Returns:
        Dict with 'items' list and 'count'.
    """
    with span("tool.get_low_stock_items"):
        items = de.get_low_stock_items()
        log.info(f"[pos-mcp] Low stock items: {len(items)}")
        return {"items": items, "count": len(items)}


@mcp.tool()
def get_slow_movers(days: int = 10) -> dict:
    """
    Return products that have had zero sales in the last N days.
    These are candidates for flash-sale promotions.

    Args:
        days: Look-back window in days (default 10).

    Returns:
        Dict with 'items' list.
    """
    with span("tool.get_slow_movers", days=days):
        items = de.get_slow_movers(days)
        log.info(f"[pos-mcp] Slow movers ({days}d): {len(items)}")
        return {"items": items, "count": len(items)}


@mcp.tool()
def get_top_sellers(n: int = 10, days: int = 30) -> dict:
    """
    Return the top N products by revenue for competitive price benchmarking.

    Args:
        n:    Number of top SKUs to return (default 10).
        days: Revenue look-back window in days (default 30).

    Returns:
        Dict with 'items' list sorted by revenue descending.
    """
    with span("tool.get_top_sellers", n=n, days=days):
        items = de.get_top_sellers(n, days)
        return {"items": items}


@mcp.tool()
def get_day_of_week_trends() -> dict:
    """
    Return average daily sales per category broken down by day of week.
    Helps the Scout correlate events with demand spikes.

    Returns:
        Dict with 'trends' list.
    """
    with span("tool.get_day_of_week_trends"):
        trends = de.get_day_of_week_trends()
        return {"trends": trends}


@mcp.tool()
def get_patients_due_for_refill(buffer_days: int = 5) -> dict:
    """
    (Pharmacy) Return patients whose medication refill is due within buffer_days.

    Args:
        buffer_days: Days before due date to trigger a reminder (default 5).

    Returns:
        Dict with 'patients' list.
    """
    with span("tool.get_patients_due_for_refill", buffer_days=buffer_days):
        patients = de.get_patients_due_for_refill(buffer_days)
        log.info(f"[pos-mcp] Patients due for refill: {len(patients)}")
        return {"patients": patients, "count": len(patients)}


@mcp.tool()
def get_stock_hours_remaining(sku: str, demand_per_hour: float) -> dict:
    """
    Estimate how many hours of stock remain given an expected demand rate.
    Used by the Scout to translate weather/event surges into urgency scores.

    Args:
        sku:              Product SKU to check.
        demand_per_hour:  Expected units sold per hour during surge.

    Returns:
        Dict with 'sku', 'hours_remaining', and 'urgency' label.
    """
    with span("tool.get_stock_hours_remaining", sku=sku):
        hours = de.get_stock_hours_remaining(sku, demand_per_hour)
        if hours < 4:
            urgency = "CRITICAL"
        elif hours < 12:
            urgency = "HIGH"
        elif hours < 24:
            urgency = "MEDIUM"
        else:
            urgency = "LOW"
        return {"sku": sku, "hours_remaining": hours, "urgency": urgency}


@mcp.tool()
def get_distributor_for_category(category: str) -> dict:
    """
    Look up the preferred distributor for a given product category.

    Args:
        category: e.g. 'Medicine', 'Grocery', 'Beverage'.

    Returns:
        Dict with distributor contact info, or empty dict if not found.
    """
    with span("tool.get_distributor_for_category", category=category):
        dist = de.get_distributor_for_category(category)
        return dist or {}


if __name__ == "__main__":
    # Run as a standalone MCP server (stdio transport by default)
    mcp.run()