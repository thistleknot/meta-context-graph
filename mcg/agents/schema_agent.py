"""Schema Agent: designs entity/relationship types, reuses proven schemas."""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.models.context import Decision, DialogueTurn
from mcg.prompts.templates import SCHEMA_AGENT


class SchemaAgent(BaseAgent):
    name = "schema_agent"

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
        document_type: str,
        domain: str,
    ) -> dict:
        """Design or reuse a schema.  Returns dict with entity/relationship types."""
        proven_schemas = self._retriever.get_proven_schemas(domain)
        patterns = self._retriever.get_patterns("schema", domain)
        tribal = self._retriever.get_tribal_knowledge(domain, project_id)

        input_summary = (
            f"Design schema for {document_type} in {domain} domain"
        )

        result = self._call(
            SCHEMA_AGENT.format(
                proven_schemas=proven_schemas,
                patterns=patterns,
                tribal_knowledge=tribal,
                document_type=document_type,
                domain=domain,
            ),
            input_summary,
        )

        proposal = json.dumps(result)
        decision = Decision(
            project_id=project_id,
            document_id=document_id,
            decision_type="schema_choice",
            input_summary=input_summary,
            assistant_proposal=proposal,
            choice=proposal,
            rationale=result.get("rationale", ""),
            alternatives_considered=result.get("alternatives_considered", []),
            confidence=result.get("confidence", 0.0),
            outcome="unknown",
            convergence_driver="auto",
            metadata_source="generated",
        )
        decision = self._cg.save_decision(decision)

        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id, role="user",
            content=input_summary, turn_index=0,
        ))
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id, role="assistant",
            content=proposal, turn_index=1,
        ))

        result["_decision_id"] = decision.id
        return result
