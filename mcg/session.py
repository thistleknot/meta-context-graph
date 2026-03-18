"""KnowledgeSession — domain-agnostic trace-and-retrieve session.

This is the generalized abstraction the user asked about.  It works for ANY
use case that benefits from accumulated decision memory:

  - Knowledge graph construction (the article's case)
  - Debugging sessions (what was tried, what fixed it)
  - Data pipeline decisions (why this transformation, not that one)
  - Support ticket resolution (what worked for this class of issue)
  - ML feature engineering (why this feature was dropped / kept)

Usage example
-------------
from mcg.session import KnowledgeSession

with KnowledgeSession(project="acme-contracts", domain="legal") as session:
    # Retrieve relevant past decisions before acting
    context = session.retrieve("schema for SOW documents")

    # Take an action (your code here)
    my_schema = design_schema(context)

    # Trace what you decided and why
    trace_id = session.trace(
        step="schema_choice",
        input_summary="Design schema for SOW contract",
        assistant_proposal="first attempt schema ...",
        choice=my_schema,
        rationale="Reused legal-contracts pattern from acme-Q1 project",
        confidence=0.85,
    )

    # Later: quality signal
    session.upvote(trace_id)          # human says "this was right"
    session.correct(                  # human says "actually, use this instead"
        trace_id,
        corrected_choice="...",
        rationale="provider means InsuranceCarrier here, not ServiceProvider",
    )
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcg.agents.base import LLMProvider, build_provider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.db.database import Database
from mcg.db.domain_graph import DomainGraph
from mcg.models.context import (
    Correction, Decision, DialogueTurn, Project, TKCandidate,
)
from mcg import config


class KnowledgeSession:
    """Domain-agnostic trace-and-retrieve session.

    Can be used with or without the full KG construction pipeline —
    suited for any process that benefits from compounding decision memory.
    """

    def __init__(
        self,
        project: str,
        domain: str = "general",
        db_path: str | Path = config.DEFAULT_DB_PATH,
        provider: LLMProvider | None = None,
    ) -> None:
        self._db = Database(db_path)
        self._cg = ContextGraph(self._db)
        self._dg = DomainGraph(self._db)
        self._retriever = ContextRetriever(self._cg, self._dg)
        # Provider is lazy — only built when an LLM call is explicitly made.
        # trace/upvote/correct/retrieve are pure DB operations: no provider needed.
        self._provider_explicit = provider
        self._domain = domain
        self._proj = self._cg.upsert_project(Project(name=project, domain=domain))
        self._session_decision_ids: list[str] = []

    def _get_provider(self) -> "LLMProvider":
        if self._provider_explicit is None:
            self._provider_explicit = build_provider()
        return self._provider_explicit

    # ------------------------------------------------------------------
    # WRITE side — trace as you work
    # ------------------------------------------------------------------

    def trace(
        self,
        step: str,
        input_summary: str,
        choice: Any,
        *,
        assistant_proposal: Any = None,
        rationale: str = "",
        confidence: float = 0.8,
        convergence_driver: str = "auto",
        metadata_source: str = "generated",
    ) -> str:
        """Record a decision trace.  Returns the trace_id."""
        choice_str = (
            json.dumps(choice) if not isinstance(choice, str) else choice
        )
        proposal_str = (
            json.dumps(assistant_proposal)
            if assistant_proposal is not None and not isinstance(assistant_proposal, str)
            else (assistant_proposal or choice_str)
        )
        decision = Decision(
            project_id=self._proj.id,
            decision_type=step,
            input_summary=input_summary,
            assistant_proposal=proposal_str,
            choice=choice_str,
            rationale=rationale,
            confidence=confidence,
            outcome="unknown",
            convergence_driver=convergence_driver,  # type: ignore[arg-type]
            metadata_source=metadata_source,
        )
        decision = self._cg.save_decision(decision)
        # Record assistant turn
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id, role="assistant",
            content=proposal_str, turn_index=0,
        ))
        self._session_decision_ids.append(decision.id)
        return decision.id

    def add_user_turn(self, trace_id: str, content: str, turn_index: int = 0) -> None:
        """Explicitly log a user message that influenced a decision.

        Call this when a human provides context, constraints, or feedback
        mid-session so the dialogue provenance is preserved.
        """
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=trace_id, role="user",
            content=content, turn_index=turn_index,
        ))
        # If user provides input before agent acts, mark as assistant_validated
        decision = self._cg.get_decision(trace_id)
        if decision and decision.get("convergence_driver") == "auto":
            self._db.execute(
                "UPDATE decisions SET convergence_driver = 'assistant_validated' WHERE id = ?",
                (trace_id,),
            )
            self._db.log_audit(
                "convergence_driver_updated", "decision", trace_id,
                details={"from": "auto", "to": "assistant_validated"},
            )

    def upvote(self, trace_id: str) -> int:
        """Human quality signal: this decision was correct.

        Returns the new upvote total.
        """
        self._db.log_audit("upvoted", "decision", trace_id, agent_name="human")
        return self._cg.upvote_decision(trace_id)

    def correct(
        self,
        trace_id: str,
        corrected_choice: Any,
        rationale: str = "",
        corrected_by: str = "user",
    ) -> None:
        """Human correction: override the agent's choice.

        Automatically:
        - Sets convergence_driver = 'user_override'
        - Creates a TKCandidate from the proposal↔correction delta
        - Logs the dialogue turn for the user's correction
        """
        decision = self._cg.get_decision(trace_id)
        if not decision:
            raise ValueError(f"No decision with id={trace_id}")

        corrected_str = (
            json.dumps(corrected_choice)
            if not isinstance(corrected_choice, str)
            else corrected_choice
        )
        correction = Correction(
            decision_id=trace_id,
            corrected_by=corrected_by,
            original_choice=decision["choice"],
            corrected_choice=corrected_str,
            correction_rationale=rationale,
        )
        self._cg.save_correction(correction)

        # Log the correction as a user dialogue turn
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=trace_id, role="user",
            content=f"Correction: {corrected_str}" + (f" — {rationale}" if rationale else ""),
            turn_index=99,  # after all assistant turns
        ))

    # ------------------------------------------------------------------
    # READ side — retrieve before you act
    # ------------------------------------------------------------------

    def retrieve(
        self, query: str, layer: int | None = None
    ) -> dict[str, Any]:
        """Retrieve relevant past context for a query.

        Returns a dict with keys: proven_schemas, patterns, tribal_knowledge,
        similar_projects.  Feed this into your prompt or decision logic.
        """
        return {
            "proven_schemas": self._retriever.get_proven_schemas(self._domain),
            "patterns": self._retriever.get_patterns(domain=self._domain),
            "tribal_knowledge": self._retriever.get_tribal_knowledge(
                self._domain, self._proj.id
            ),
            "similar_projects": self._cg.list_projects(domain=self._domain),
        }

    def similar_sessions(self) -> list[dict]:
        """Find past projects in the same domain sorted by success rate."""
        return self._cg.list_projects(domain=self._domain)

    def get_procedure(self, doc_type: str) -> dict | None:
        """Retrieve the best proven procedural pattern for a document type."""
        patterns = self._cg.get_patterns(pattern_type="schema", domain=self._domain)
        for p in patterns:
            data = p.get("pattern_data", {})
            if doc_type.lower() in str(data).lower():
                return p
        return patterns[0] if patterns else None

    def get_decisions(self, limit: int = 50) -> list[dict]:
        """Return recent decisions for this project."""
        return self._cg.get_recent_decisions_for_project(self._proj.id, limit)

    def get_dialogue(self, trace_id: str) -> list[dict]:
        """Return the full dialogue history for a decision."""
        return self._cg.get_dialogue(trace_id)

    def pending_candidates(self) -> list[dict]:
        """TK candidates derived from correction deltas that await review."""
        return self._cg.get_pending_tk_candidates(domain=self._domain)

    # ------------------------------------------------------------------
    # Context manager support
    # ------------------------------------------------------------------

    def __enter__(self) -> "KnowledgeSession":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # Mark all session decisions as failed if an exception occurred
        if exc_type is not None:
            for did in self._session_decision_ids:
                d = self._cg.get_decision(did)
                if d and d["outcome"] == "unknown":
                    self._cg.update_decision_outcome(did, "failure")
        self._db.close()
