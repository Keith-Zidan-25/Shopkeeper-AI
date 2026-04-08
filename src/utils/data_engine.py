"""
utils/data_engine.py — High-speed analytics using Polars.

All heavy-lifting SQL → DataFrame transformations live here so that
MCP server tools stay thin and agents stay stateless.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import sqlalchemy as sa

import json
_sa_path = os.path.join(os.path.dirname(__file__), "..", "..", "service-account.json")
_default_project = "shopkeeper-ai"
if os.path.exists(_sa_path):
    with open(_sa_path) as f:
        _sa_data = json.load(f)
        _default_project = _sa_data.get("project_id", _default_project)

DB_URL = os.getenv("DATABASE_URL", f"bigquery://{_default_project}/shopkeep_vitals")
_engine = sa.create_engine(DB_URL)


# ── Generic helpers ──────────────────────────────────────────────────────────
def _query(sql: str) -> pl.DataFrame:
    with _engine.connect() as conn:
        return pl.read_database(sql, conn)


# ── Inventory Analytics ──────────────────────────────────────────────────────
def get_expiring_items(days: int = 30) -> list[dict[str, Any]]:
    """Return inventory batches expiring within `days` days."""
    
    cutoff = (date.today() + timedelta(days=days)).isoformat()
    today  = date.today().isoformat()
    df = _query(f"""
        SELECT i.sku, p.name, p.category, i.batch_no, i.quantity,
               i.expiry_date, p.sell_price,
               DATE_DIFF(DATE(i.expiry_date), DATE('{today}'), DAY) AS days_to_expiry
        FROM inventory i
        JOIN products p ON p.sku = i.sku
        WHERE i.expiry_date <= '{cutoff}'
          AND i.quantity > 0
        ORDER BY i.expiry_date ASC
    """)
    return df.to_dicts()


def get_low_stock_items() -> list[dict[str, Any]]:
    """Return products whose total stock is below their reorder point."""
    
    df = _query("""
        SELECT p.sku, p.name, p.category, p.reorder_point,
               p.max_stock, COALESCE(SUM(i.quantity), 0) AS current_stock,
               ROUND(100.0 * COALESCE(SUM(i.quantity), 0) / p.max_stock, 1) AS stock_pct
        FROM products p
        LEFT JOIN inventory i ON i.sku = p.sku AND i.quantity > 0
        GROUP BY p.sku, p.name, p.category, p.reorder_point, p.max_stock
        HAVING current_stock <= p.reorder_point
        ORDER BY stock_pct ASC
    """)
    return df.to_dicts()


def get_slow_movers(days: int = 10) -> list[dict[str, Any]]:
    """Return products with zero sales in the last `days` days."""
    
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    df = _query(f"""
        SELECT p.sku, p.name, p.category,
               COALESCE(SUM(i.quantity), 0) AS current_stock,
               COALESCE(recent.total_sold, 0) AS sold_last_{days}_days
        FROM products p
        LEFT JOIN inventory i ON i.sku = p.sku AND i.quantity > 0
        LEFT JOIN (
            SELECT sku, SUM(quantity) AS total_sold
            FROM sales
            WHERE sale_date >= '{cutoff}'
            GROUP BY sku
        ) recent ON recent.sku = p.sku
        GROUP BY p.sku, p.name, p.category, recent.total_sold
        HAVING sold_last_{days}_days = 0 AND current_stock > 0
    """)
    return df.to_dicts()


# ── Sales Trend Analytics ─────────────────────────────────────────────────────
def get_daily_sales_trend(sku: str, days: int = 30) -> list[dict[str, Any]]:
    """Return daily sales quantity for a given SKU over the last N days."""
    
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    df = _query(f"""
        SELECT sale_date, SUM(quantity) AS total_qty,
               SUM(quantity * sale_price) AS revenue
        FROM sales
        WHERE sku = '{sku}' AND sale_date >= '{cutoff}'
        GROUP BY sale_date
        ORDER BY sale_date ASC
    """)
    return df.to_dicts()


def get_top_sellers(n: int = 10, days: int = 30) -> list[dict[str, Any]]:
    """Return the top N SKUs by revenue over the last `days` days."""
    
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    df = _query(f"""
        SELECT s.sku, p.name, p.category,
               SUM(s.quantity) AS units_sold,
               ROUND(SUM(s.quantity * s.sale_price), 2) AS revenue
        FROM sales s
        JOIN products p ON p.sku = s.sku
        WHERE s.sale_date >= '{cutoff}'
        GROUP BY s.sku, p.name, p.category
        ORDER BY revenue DESC
        LIMIT {n}
    """)
    return df.to_dicts()


def get_day_of_week_trends() -> list[dict[str, Any]]:
    """Return average sales per day-of-week per category (trend discovery)."""
    
    df = _query("""
        SELECT p.category,
               CASE EXTRACT(DAYOFWEEK FROM sale_date)
                   WHEN 1 THEN 'Sunday'    WHEN 2 THEN 'Monday'
                   WHEN 3 THEN 'Tuesday'   WHEN 4 THEN 'Wednesday'
                   WHEN 5 THEN 'Thursday'  WHEN 6 THEN 'Friday'
                   WHEN 7 THEN 'Saturday'
               END AS day_of_week,
               ROUND(AVG(daily.total), 1) AS avg_daily_units
        FROM (
            SELECT sku, sale_date, SUM(quantity) AS total
            FROM sales
            GROUP BY sku, sale_date
        ) daily
        JOIN products p ON p.sku = daily.sku
        GROUP BY 1, 2
        ORDER BY 1, 2
    """)
    return df.to_dicts()


def get_stock_hours_remaining(sku: str, demand_per_hour: float) -> float:
    """Estimate how many hours of stock remain given a demand rate."""
    
    rows = _query(f"""
        SELECT COALESCE(SUM(quantity), 0) AS total
        FROM inventory WHERE sku = '{sku}' AND quantity > 0
    """).to_dicts()
    stock = rows[0]["total"] if rows else 0
    
    if demand_per_hour <= 0:
        return float("inf")
    return round(stock / demand_per_hour, 1)


# ── Patient Analytics (Pharmacy) ─────────────────────────────────────────────
def get_patients_due_for_refill(buffer_days: int = 5) -> list[dict[str, Any]]:
    """Return patients whose refill is due within `buffer_days` days."""
    
    today = date.today().isoformat()
    df = _query(f"""
        SELECT pt.patient_id, pt.name, pt.phone, pt.refill_days,
               pt.last_purchase, pt.medicine_sku, p.name AS medicine_name,
               DATE_DIFF(DATE('{today}'), DATE(pt.last_purchase), DAY) AS days_since_purchase,
               pt.refill_days - DATE_DIFF(DATE('{today}'), DATE(pt.last_purchase), DAY) AS days_remaining
        FROM patients pt
        JOIN products p ON p.sku = pt.medicine_sku
        WHERE (pt.refill_days - DATE_DIFF(DATE('{today}'), DATE(pt.last_purchase), DAY)) <= {buffer_days}
    """)
    return df.to_dicts()


# ── Distributor Lookup ────────────────────────────────────────────────────────
def get_distributor_for_category(category: str) -> dict[str, Any] | None:
    """Find the best distributor for a given product category."""
    
    df = _query(f"""
        SELECT * FROM distributors
        WHERE ',' || categories || ',' LIKE '%,{category},%'
           OR categories LIKE '%{category}%'
        LIMIT 1
    """)
    rows = df.to_dicts()
    return rows[0] if rows else None