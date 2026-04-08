"""
agents/orchestrator.py — Primary Shop Manager Agent

Intent-driven Hub-and-Spoke orchestrator that:
  1. Receives a natural-language query from the shop owner.
  2. Classifies the query into intents (Phase 0).
  3. Dispatches only the agents relevant to those intents (Phase 1).
  4. Feeds their findings to the Negotiator with intent filters (Phase 2).
  5. Returns a focused action plan — no unnecessary data.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.agents.sentry     import InventorySentryAgent
from src.agents.scout      import NeighborhoodScoutAgent
from src.agents.negotiator import TradeNegotiatorAgent
from src.agents.intent     import IntentClassifierAgent
from src.utils.logger      import agent_log, span, console
import yaml

AGENT_NAME = "ShopManager"
SHOP_NAME  = os.getenv("SHOP_NAME", "My Corner Store")
SHOP_CITY  = "Mumbai"


class OrchestratorAgent:
    """
    Primary orchestrating agent.  Can be used standalone (Python) or
    wrapped as the `root_agent` in a Google ADK project.
    """

    def __init__(self):
        # Load intent classifier config
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "agent.yaml")) as f:
            config = yaml.safe_load(f)
            intent_prompt = config.get("intent_classifier", {}).get("instructions", "")
            
        self.intent     = IntentClassifierAgent(system_prompt=intent_prompt)
        self.sentry     = InventorySentryAgent()
        self.scout      = NeighborhoodScoutAgent(location=SHOP_CITY)
        self.negotiator = TradeNegotiatorAgent()

    # ── Main entry point ──────────────────────────────────────────────────────
    def run(self, query: str) -> dict[str, Any]:
        """
        Process a natural-language owner query end-to-end.

        Args:
            query: e.g. "What should I do today?" or
                        "It's going to rain heavily this weekend."

        Returns:
            Full result dict including action plan and all agent reports.
        """
        
        with span("orchestrator.run", query=query):
            agent_log(AGENT_NAME, f" Processing: '{query}'")

            # ── Phase 0: Intent Classification ───────────────────────────────
            console.rule("[bold magenta]Phase 0: Intent Classification (Agent)[/bold magenta]")
            classification = self.intent.run(query)
            intents          = classification["intents"]
            needs_sentry     = classification["needs_sentry"]
            needs_scout      = classification["needs_scout"]
            needs_negotiator = classification["needs_negotiator"]
            negotiator_tasks = classification["negotiator_tasks"]

            agent_log(AGENT_NAME,
                      f"Intents: {intents} → "
                      f"sentry={'✅' if needs_sentry else '⏭️'}  "
                      f"scout={'✅' if needs_scout else '⏭️'}  "
                      f"negotiator={'✅' if needs_negotiator else '⏭️'}")

            # ── Phase 1: Selective Discovery ─────────────────────────────────
            console.rule("[bold cyan]Phase 1: Selective Discovery[/bold cyan]")
            sentry_result: dict = {}
            scout_result:  dict = {}
            errors: list[str]   = []

            threads: list[threading.Thread] = []

            if needs_sentry:
                def _run_sentry():
                    try:
                        sentry_result.update(self.sentry.run())
                    except Exception as exc:
                        errors.append(f"Sentry error: {exc}")
                        agent_log(AGENT_NAME, f"Sentry failed: {exc}", "error")
                t = threading.Thread(target=_run_sentry, daemon=True)
                threads.append(t)
                t.start()
            else:
                agent_log(AGENT_NAME, "⏭️  Sentry skipped (not needed for this intent)")

            if needs_scout:
                def _run_scout():
                    try:
                        scout_result.update(self.scout.run(sentry_report={}))
                    except Exception as exc:
                        errors.append(f"Scout error: {exc}")
                        agent_log(AGENT_NAME, f"Scout failed: {exc}", "error")
                t = threading.Thread(target=_run_scout, daemon=True)
                threads.append(t)
                t.start()
            else:
                agent_log(AGENT_NAME, "⏭️  Scout skipped (not needed for this intent)")

            for t in threads:
                t.join(timeout=60)

            # Re-run scout with sentry data for cross-correlation
            if needs_sentry and needs_scout and sentry_result and not errors:
                agent_log(AGENT_NAME, "Re-correlating Scout with Sentry data …")
                scout_result.update(self.scout.run(sentry_report=sentry_result))

            # ── Phase 2: Conditional Execution ───────────────────────────────
            negotiator_result: dict = {}

            if needs_negotiator and (sentry_result or scout_result):
                console.rule("[bold cyan]Phase 2: Negotiator (filtered)[/bold cyan]")
                negotiator_result = self.negotiator.run(
                    sentry_report=sentry_result,
                    scout_report=scout_result,
                    intents=intents,
                )
            else:
                agent_log(AGENT_NAME, "⏭️  Negotiator skipped (info-only query)")

            # ── Phase 3: Present Action Plan ─────────────────────────────────
            console.rule("[bold green] Action Plan[/bold green]")
            plan = negotiator_result.get("action_plan", "No actions generated.")
            console.print(plan)

            return {
                "query":             query,
                "intents":           list(intents),
                "sentry_report":     sentry_result,
                "scout_report":      scout_result,
                "negotiator_report": negotiator_result,
                "action_plan":       plan,
                "errors":            errors,
            }

    # ── HITL Approval Loop ────────────────────────────────────────────────────
    def interactive_approval_loop(self, result: dict) -> None:
        """
        Walk the shop owner through each draft message and ask for approval
        before dispatching. This is the Human-in-the-Loop guardrail.
        """
        neg = result.get("negotiator_report", {})
        all_drafts = (
            neg.get("restock_orders", []) +
            neg.get("promotions", []) +
            neg.get("refill_reminders", [])
        )

        if not all_drafts:
            console.print("[green] No messages to approve.[/green]")
            return

        console.rule("[bold yellow]  HITL Approval Required[/bold yellow]")
        console.print(
            f"[yellow]{len(all_drafts)} message draft(s) require your approval. "
            f"Type [bold]y[/bold] to send, [bold]n[/bold] to skip, "
            f"[bold]q[/bold] to quit.[/yellow]\n"
        )

        sent = 0
        for i, draft in enumerate(all_drafts, 1):
            console.print(f"[bold]Draft {i}/{len(all_drafts)}[/bold]")
            console.print(f"  Type    : [cyan]{draft.get('type')}[/cyan]")
            console.print(f"  Channel : {draft.get('channel', 'whatsapp')}")
            to = draft.get("patient_phone") or draft.get("distributor_phone") or "(loyalty customers)"
            console.print(f"  To      : {to}")
            console.print(f"\n[dim]{draft.get('draft_message', '')}[/dim]\n")

            try:
                choice = input("  Send this message? [y/n/q]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[yellow]Approval loop interrupted.[/yellow]")
                break

            if choice == "q":
                console.print("[yellow]Exiting approval loop.[/yellow]")
                break
            elif choice == "y":
                self._dispatch_draft(draft)
                sent += 1
            else:
                console.print("[dim]  Skipped.[/dim]\n")

        console.print(f"\n[green] {sent}/{len(all_drafts)} message(s) dispatched.[/green]")

    @staticmethod
    def _dispatch_draft(draft: dict) -> None:
        """Dispatch an approved draft via the appropriate channel."""
        
        channel = draft.get("channel", "whatsapp")
        
        if channel == "whatsapp":
            try:
                from src.mcp_servers.comms_server import send_whatsapp_message
                
                to    = draft.get("patient_phone") or draft.get("distributor_phone") or ""
                body  = draft.get("draft_message", "")
                
                if to:
                    result = send_whatsapp_message(to=to, body=body)
                    console.print(f"  [green] Sent — status: {result.get('status')}[/green]\n")
                else:
                    console.print("  [yellow] No recipient phone — message not sent.[/yellow]\n")
            except Exception as exc:
                console.print(f"  [red] Send failed: {exc}[/red]\n")
        else:
            console.print(f"  [dim]Channel '{channel}' dispatch not yet implemented.[/dim]\n")