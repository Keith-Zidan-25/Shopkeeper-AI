"""
schemas.py — Pydantic request/response models for the ShopKeep AI API.

These models filter verbose agent output to only the fields
relevant for the client. Full raw data goes to log files.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


# ── Request Models ────────────────────────────────────────────────────────────

class QueryRequest(BaseModel):
    query: str = Field(..., description="Natural-language query for the shop")


class ApproveRequest(BaseModel):
    session_id: str = Field(..., description="Session ID from the /query response")
    action_id: int = Field(..., description="Index of the action to approve or reject")
    approved: bool = Field(..., description="True to send, False to skip")


# ── Shared / Nested Models ───────────────────────────────────────────────────

class ActionItem(BaseModel):
    """A single actionable draft (restock order, promo, or refill reminder)."""
    id: int
    type: str
    priority: str = "MEDIUM"
    item_name: str = ""
    recipient: str = ""
    channel: str = "whatsapp"
    draft_message: str = ""
    requires_approval: bool = True


# ── /query Response ──────────────────────────────────────────────────────────

class QueryResponse(BaseModel):
    session_id: str = Field(..., description="Use this ID when calling /approve")
    query: str
    intents: list[str] = Field(default_factory=list, description="Classified intents for this query")
    action_plan: str
    actions: list[ActionItem]
    summary: str
    errors: list[str] = []


# ── /sentry Response ─────────────────────────────────────────────────────────

class ExpiringItem(BaseModel):
    name: str
    sku: str
    days_to_expiry: int
    quantity: int | float = 0


class LowStockItem(BaseModel):
    name: str
    sku: str
    category: str
    current_stock: int | float
    max_stock: int | float


class SlowMover(BaseModel):
    name: str
    sku: str
    days_since_last_sale: int | float


class PatientDue(BaseModel):
    name: str
    medicine_name: str
    days_remaining: int | float


class SentryResponse(BaseModel):
    summary: str
    expiring_critical: list[ExpiringItem]
    expiring_warning: list[ExpiringItem]
    low_stock_items: list[LowStockItem]
    slow_movers: list[SlowMover]
    patients_due_refill: list[PatientDue]


# ── /scout Response ──────────────────────────────────────────────────────────

class WeatherAlert(BaseModel):
    type: str = ""
    date: str = ""
    description: str = ""


class DemandForecastItem(BaseModel):
    trigger: str
    category: str = ""
    note: str = ""
    urgency: str | None = None


class ActionTrigger(BaseModel):
    action: str
    priority: str = "MEDIUM"
    item: str = ""
    reason: str = ""


class ScoutResponse(BaseModel):
    weather_alerts: list[WeatherAlert]
    local_events: list[str]
    demand_forecast: list[DemandForecastItem]
    action_triggers: list[ActionTrigger]


# ── /approve Response ────────────────────────────────────────────────────────

class ApproveResponse(BaseModel):
    action_id: int
    status: str
    message: str


# ── /health Response ─────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "shopkeep-ai"
