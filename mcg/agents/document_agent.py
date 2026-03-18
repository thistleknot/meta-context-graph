"""Document Agent: classifies documents, surfaces similar past projects."""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.models.context import Decision, DialogueTurn
from mcg.prompts.templates import DOCUMENT_AGENT
from mcg import config


class DocumentAgent(BaseAgent):
    name = "document_agent"

    def __init__(
        self,
        cg: ContextGraph,
        retriever: ContextRetriever,
        provider: LLMProvider | None = None,
    ) -> None:
        super().__init__(provider)
        self._cg = cg
        self._retriever = retriever

    def run(
        self,
        project_id: str,
        document_id: str,
        document_sample: str,
        domain: str,
    ) -> dict:
        """Classify the document.  Returns the LLM classification dict."""
        context = self._retriever.get_document_context(domain, project_id)

        # Record user intent turn
        input_summary = f"Classify document (domain hint: {domain})"
        user_turn = DialogueTurn(
            decision_id="__pending__",   # updated after decision saved
            role="user",
            content=input_summary,
            turn_index=0,
        )

        result = self._call(
            DOCUMENT_AGENT,
            json.dumps({
                "document_sample": document_sample[:config.DOC_SAMPLE_SIZE],
                "context": context,
            }),
        )

        # Merge domain hint if LLM returned "other" but we have a hint
        if result.get("domain") == "other" and domain and domain != "other":
            result["domain"] = domain

        proposal = json.dumps(result)
        decision = Decision(
            project_id=project_id,
            document_id=document_id,
            decision_type="classification",
            input_summary=input_summary,
            assistant_proposal=proposal,
            choice=proposal,
            rationale=result.get("rationale", ""),
            confidence=result.get("classification_confidence", 0.0),
            outcome="unknown",
            convergence_driver="auto",
            metadata_source="generated",
        )
        decision = self._cg.save_decision(decision)

        # Record dialogue turns now that we have a decision_id
        user_turn.decision_id = decision.id
        self._cg.save_dialogue_turn(user_turn)
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id,
            role="assistant",
            content=proposal,
            turn_index=1,
        ))

        result["_decision_id"] = decision.id
        return result
