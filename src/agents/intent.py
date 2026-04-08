"""
agents/intent.py — Query Intent Classifier Agent

Classifies the shop owner's natural-language query into one or more intents 
so the orchestrator can dispatch only the relevant agents.
Implements a hybrid approach: fast keyword matching first, falling back to LLM.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from google import genai
from src.utils.logger import agent_log, span

AGENT_NAME = "IntentClassifier"

# Read model from env, allowing user to set Gemma models or fallback to gemini-2.0-flash-lite
_MODEL = os.getenv("INTENT_MODEL", "gemini-2.0-flash-lite")

ALL_INTENTS = frozenset({
    "STOCK_CHECK",
    "EXPIRY_CHECK",
    "REFILL_CHECK",
    "TREND_CHECK",
    "WEATHER_INTEL",
    "MARKET_INTEL",
    "FULL_REVIEW",
})

# ── Intent → Agent routing config ────────────────────────────────────────────
INTENT_AGENTS: dict[str, set[str]] = {
    "STOCK_CHECK":   {"sentry"},
    "EXPIRY_CHECK":  {"sentry"},
    "REFILL_CHECK":  {"sentry"},
    "TREND_CHECK":   {"sentry"},
    "WEATHER_INTEL": {"scout"},
    "MARKET_INTEL":  {"scout"},
    "FULL_REVIEW":   {"sentry", "scout"},
}

INTENT_NEGOTIATOR_TASKS: dict[str, set[str]] = {
    "STOCK_CHECK":   {"restock"},
    "EXPIRY_CHECK":  set(),
    "REFILL_CHECK":  {"refills"},
    "TREND_CHECK":   set(),
    "WEATHER_INTEL": {"promotions"},
    "MARKET_INTEL":  set(),
    "FULL_REVIEW":   {"restock", "promotions", "refills"},
}

# ── Keyword Heuristics ────────────────────────────────────────────────────────
KEYWORD_MAPPING = {
    "stock": "STOCK_CHECK",
    "inventory": "STOCK_CHECK",
    "stock out": "STOCK_CHECK",
    "out of stock": "STOCK_CHECK",
    "expir": "EXPIRY_CHECK",
    "refill": "REFILL_CHECK",
    "prescript": "REFILL_CHECK",
    "patient": "REFILL_CHECK",
    "trend": "TREND_CHECK",
    "selling well": "TREND_CHECK",
    "slow": "TREND_CHECK",
    "weather": "WEATHER_INTEL",
    "rain": "WEATHER_INTEL",
    "sun": "WEATHER_INTEL",
    "hot": "WEATHER_INTEL",
    "cold": "WEATHER_INTEL",
    "competitor": "MARKET_INTEL",
    "event": "MARKET_INTEL",
    "price": "MARKET_INTEL",
    "briefing": "FULL_REVIEW",
    "today": "FULL_REVIEW",
    "overview": "FULL_REVIEW",
    "everything": "FULL_REVIEW"
}

class IntentClassifierAgent:
    """Classifies query intent using heuristics and/or LLM."""

    def __init__(self, system_prompt: str = ""):
        self.system_prompt = system_prompt

    def _heuristic_match(self, query: str) -> set[str]:
        q = query.lower()
        matched = set()
        for kw, intent in KEYWORD_MAPPING.items():
            if kw in q:
                matched.add(intent)
        return matched

    def _llm_match(self, query: str) -> set[str]:
        try:
            client = genai.Client()
            response = client.models.generate_content(
                model=_MODEL,
                contents=f"Query: {query}",
                config=genai.types.GenerateContentConfig(
                    system_instruction=self.system_prompt,
                    temperature=0.0,
                    max_output_tokens=100,
                ),
            )

            raw_text = response.text.strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").removeprefix("json").strip()
            
            intent_list = json.loads(raw_text)
            intents = {i for i in intent_list if i in ALL_INTENTS}
            return intents
        except BaseException as exc:
            agent_log(AGENT_NAME, f"LLM classification failed ({exc}).", "warning")
            return set()

    def run(self, query: str) -> dict[str, Any]:
        """
        Produce a classification response for a given query.
        """
        with span("agent.intent.run", query=query):
            agent_log(AGENT_NAME, f"Classifying: '{query}'")

            # 1. Try keyword heuristics first (fast, rate-limit immune)
            intents = self._heuristic_match(query)
            
            # 2. If heuristics fail to find anything, try the LLM
            if not intents:
                agent_log(AGENT_NAME, "No keywords matched, falling back to LLM...")
                intents = self._llm_match(query)

            # 3. Ultimate Fallback: FULL_REVIEW
            if not intents:
                agent_log(AGENT_NAME, "No intents resolved, defaulting to FULL_REVIEW")
                intents = {"FULL_REVIEW"}

            needs_sentry = any("sentry" in INTENT_AGENTS.get(i, set()) for i in intents)
            needs_scout  = any("scout"  in INTENT_AGENTS.get(i, set()) for i in intents)
            
            negotiator_tasks: set[str] = set()
            for intent in intents:
                negotiator_tasks |= INTENT_NEGOTIATOR_TASKS.get(intent, set())
            needs_negotiator = bool(negotiator_tasks)

            agent_log(
                AGENT_NAME,
                f"Resolved Intents: {intents} | sentry={needs_sentry} scout={needs_scout} "
                f"negotiator={needs_negotiator} tasks={negotiator_tasks}"
            )

            return {
                "intents":          intents,
                "needs_sentry":     needs_sentry,
                "needs_scout":      needs_scout,
                "needs_negotiator": needs_negotiator,
                "negotiator_tasks": negotiator_tasks,
            }
