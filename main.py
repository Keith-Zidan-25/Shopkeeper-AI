#!/usr/bin/env python3
"""
main.py — ShopKeep AI FastAPI Server

Exposes the multi-agent pipeline (Sentry → Scout → Negotiator) as a
REST API. Only client-relevant data is returned in responses; full
raw agent output is written to rotating log files under ``logs/``.

Start:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# ── Load environment ──────────────────────────────────────────────────────────
_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)
else:
    load_dotenv(Path(__file__).parent / ".env.example")

# Local testing: use service-account.json if present
_sa_path = Path(__file__).parent / "service-account.json"
if _sa_path.exists() and not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(_sa_path)

# ── Project root on path ─────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from schemas import (
    ActionItem,
    ActionTrigger,
    ApproveRequest,
    ApproveResponse,
    DemandForecastItem,
    ExpiringItem,
    HealthResponse,
    LowStockItem,
    PatientDue,
    QueryRequest,
    QueryResponse,
    ScoutResponse,
    SentryResponse,
    SlowMover,
    WeatherAlert,
)
from src.utils.file_logger import get_file_logger
from src.utils.logger import log
from src.agents.orchestrator import OrchestratorAgent
from src.agents.scout import NeighborhoodScoutAgent
from src.agents.sentry import InventorySentryAgent

api_logger = get_file_logger("api", "logs/api.log")
agent_logger = get_file_logger("agents", "logs/agents.log")

_draft_store: dict[str, list[dict]] = {}

def _ensure_db() -> None:
    """Seed the database if it doesn't exist."""
    db_path = Path("data/shop_vitals.db")
    if not db_path.exists():
        log.info("Database not found — seeding demo data …")
        
        import seed_db
        log.info("Database ready.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _ensure_db()
    api_logger.info("ShopKeep AI server started on port 8000")
    yield
    api_logger.info("ShopKeep AI server shutting down")


app = FastAPI(
    title="ShopKeep AI",
    description="Autonomous Digital Manager for Small Retail",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_static_dir = Path(__file__).parent / "static"
_static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")


def _build_action_items(negotiator_report: dict) -> list[ActionItem]:
    """Flatten restock_orders + promotions + refill_reminders into ActionItems."""

    items: list[ActionItem] = []
    idx = 0

    for order in negotiator_report.get("restock_orders", []):
        item_names = ", ".join(i["name"] for i in order.get("items", []))
        items.append(ActionItem(
            id=idx,
            type=order.get("type", "RESTOCK_ORDER"),
            priority="HIGH",
            item_name=item_names or order.get("distributor_name", ""),
            recipient=order.get("distributor_phone", "") or order.get("distributor_name", ""),
            channel=order.get("channel", "whatsapp"),
            draft_message=order.get("draft_message", ""),
            requires_approval=order.get("requires_approval", True),
        ))
        idx += 1

    for promo in negotiator_report.get("promotions", []):
        items.append(ActionItem(
            id=idx,
            type=promo.get("type", "PROMOTION"),
            priority="MEDIUM",
            item_name=promo.get("item_name", ""),
            recipient="loyalty_customers",
            channel=promo.get("channel", "whatsapp"),
            draft_message=promo.get("draft_message", ""),
            requires_approval=promo.get("requires_approval", True),
        ))
        idx += 1

    for refill in negotiator_report.get("refill_reminders", []):
        items.append(ActionItem(
            id=idx,
            type=refill.get("type", "REFILL_REMINDER"),
            priority="HIGH",
            item_name=refill.get("medicine", ""),
            recipient=refill.get("patient_phone", "") or refill.get("patient_name", ""),
            channel=refill.get("channel", "whatsapp"),
            draft_message=refill.get("draft_message", ""),
            requires_approval=refill.get("requires_approval", True),
        ))
        idx += 1

    return items


def _build_sentry_response(raw: dict) -> SentryResponse:
    """Convert raw sentry dict → filtered SentryResponse."""

    expiring = raw.get("expiring", {})

    return SentryResponse(
        summary=raw.get("summary", ""),
        expiring_critical=[
            ExpiringItem(
                name=i.get("name", ""),
                sku=i.get("sku", ""),
                days_to_expiry=i.get("days_to_expiry", 0),
                quantity=i.get("quantity", 0),
            )
            for i in expiring.get("critical", [])
        ],
        expiring_warning=[
            ExpiringItem(
                name=i.get("name", ""),
                sku=i.get("sku", ""),
                days_to_expiry=i.get("days_to_expiry", 0),
                quantity=i.get("quantity", 0),
            )
            for i in expiring.get("warning", [])
        ],
        low_stock_items=[
            LowStockItem(
                name=i.get("name", ""),
                sku=i.get("sku", ""),
                category=i.get("category", ""),
                current_stock=i.get("current_stock", 0),
                max_stock=i.get("max_stock", 0),
            )
            for i in raw.get("stock_outs", [])
        ],
        slow_movers=[
            SlowMover(
                name=i.get("name", ""),
                sku=i.get("sku", ""),
                days_since_last_sale=i.get("days_since_last_sale", 0),
            )
            for i in raw.get("slow_movers", [])
        ],
        patients_due_refill=[
            PatientDue(
                name=i.get("name", ""),
                medicine_name=i.get("medicine_name", ""),
                days_remaining=i.get("days_remaining", 0),
            )
            for i in raw.get("patients_due_refill", [])
        ],
    )


def _build_scout_response(raw: dict) -> ScoutResponse:
    """Convert raw scout dict → filtered ScoutResponse."""

    weather = raw.get("weather_alert", {})
    alerts = weather.get("alerts", [])
    events = raw.get("local_events", [])

    return ScoutResponse(
        weather_alerts=[
            WeatherAlert(
                type=a.get("type", ""),
                date=a.get("date", ""),
                description=a.get("description", a.get("message", "")),
            )
            for a in alerts
        ],
        local_events=[
            (e.get("name", str(e)) if isinstance(e, dict) else str(e))
            for e in events
        ],
        demand_forecast=[
            DemandForecastItem(
                trigger=f.get("trigger", ""),
                category=f.get("category", ""),
                note=f.get("note", ""),
                urgency=f.get("urgency"),
            )
            for f in raw.get("demand_forecast", [])
        ],
        action_triggers=[
            ActionTrigger(
                action=t.get("action", ""),
                priority=t.get("priority", "MEDIUM"),
                item=t.get("name", "") or t.get("item", ""),
                reason=t.get("reason", ""),
            )
            for t in raw.get("action_triggers", [])
        ],
    )


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Lightweight liveness probe."""
    return HealthResponse()


@app.post("/query", response_model=QueryResponse)
async def run_query(req: QueryRequest):
    """
    Run the full multi-agent pipeline (Sentry → Scout → Negotiator)
    for a natural-language query and return a filtered action plan.
    """
    api_logger.info(f"POST /query — query={req.query!r}")

    orchestrator = OrchestratorAgent()
    result = orchestrator.run(req.query)

    agent_logger.info(
        "Full orchestrator result:\n%s",
        json.dumps(result, default=str, indent=2),
    )

    neg = result.get("negotiator_report", {})
    actions = _build_action_items(neg)

    # Store raw drafts for the /approve flow
    session_id = str(uuid.uuid4())
    all_drafts = (
        neg.get("restock_orders", [])
        + neg.get("promotions", [])
        + neg.get("refill_reminders", [])
    )
    _draft_store[session_id] = all_drafts

    # Build a one-line summary from the sentry report
    sentry_summary = result.get("sentry_report", {}).get("summary", "")

    response = QueryResponse(
        session_id=session_id,
        query=req.query,
        intents=result.get("intents", []),
        action_plan=result.get("action_plan", ""),
        actions=actions,
        summary=sentry_summary or "Pipeline complete.",
        errors=result.get("errors", []),
    )

    api_logger.info(
        "POST /query response — session=%s, actions=%d",
        session_id,
        len(actions),
    )
    return response


@app.get("/sentry", response_model=SentryResponse)
async def run_sentry():
    """Run the Inventory Sentry agent standalone and return filtered vitals."""
    api_logger.info("GET /sentry")

    agent = InventorySentryAgent()
    raw = agent.run()

    agent_logger.info(
        "Sentry raw result:\n%s",
        json.dumps(raw, default=str, indent=2),
    )

    response = _build_sentry_response(raw)
    api_logger.info("GET /sentry — response sent")
    return response


@app.get("/scout", response_model=ScoutResponse)
async def run_scout():
    """Run the Neighborhood Scout agent standalone and return intelligence."""
    api_logger.info("GET /scout")

    agent = NeighborhoodScoutAgent()
    raw = agent.run()

    agent_logger.info(
        "Scout raw result:\n%s",
        json.dumps(raw, default=str, indent=2),
    )

    response = _build_scout_response(raw)
    api_logger.info("GET /scout — response sent")
    return response


@app.post("/approve", response_model=ApproveResponse)
async def approve_draft(req: ApproveRequest):
    """
    Approve or reject a single draft message from a previous /query session.
    Approved drafts are dispatched via the configured channel (e.g. WhatsApp).
    """
    api_logger.info(
        "POST /approve — session=%s, action_id=%d, approved=%s",
        req.session_id,
        req.action_id,
        req.approved,
    )

    drafts = _draft_store.get(req.session_id)
    if drafts is None:
        raise HTTPException(
            status_code=404,
            detail=f"Session '{req.session_id}' not found or expired.",
        )

    if req.action_id < 0 or req.action_id >= len(drafts):
        raise HTTPException(
            status_code=404,
            detail=f"Action ID {req.action_id} not found in session "
                   f"(valid range: 0–{len(drafts) - 1}).",
        )

    draft = drafts[req.action_id]

    if not req.approved:
        api_logger.info("Draft %d skipped by user", req.action_id)
        return ApproveResponse(
            action_id=req.action_id,
            status="skipped",
            message="Draft was not approved.",
        )

    # Dispatch the approved draft
    try:
        OrchestratorAgent._dispatch_draft(draft)
        agent_logger.info(
            "Draft dispatched:\n%s",
            json.dumps(draft, default=str, indent=2),
        )
        return ApproveResponse(
            action_id=req.action_id,
            status="sent",
            message="Message dispatched successfully.",
        )
    except Exception as exc:
        agent_logger.error("Dispatch failed for action %d: %s", req.action_id, exc)
        return ApproveResponse(
            action_id=req.action_id,
            status="failed",
            message=f"Dispatch failed: {exc}",
        )



@app.get("/", include_in_schema=False)
async def root():
    """Serve the dashboard UI."""
    return FileResponse(str(_static_dir / "index.html"))


if __name__ == "__main__":
    import uvicorn
    
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)