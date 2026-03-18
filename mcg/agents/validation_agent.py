"""Validation Agent: quality-checks the extracted knowledge graph."""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.db.domain_graph import DomainGraph
from mcg.models.context import Decision, DialogueTurn
from mcg.prompts.templates import VALIDATION_AGENT


class ValidationAgent(BaseAgent):
    name = "validation_agent"

    def __init__(
        self,
        cg: ContextGraph,
        dg: DomainGraph,
        retriever: ContextRetriever,
        provider: LLMProvider | None = None,
    ) -> None:
        super().__init__(provider)
        self._cg = cg
        self._dg = dg
        self._retriever = retriever

    def run(
        self,
        project_id: str,
        document_id: str,
        domain: str,
        document_type: str,
        schema: dict,
    ) -> dict:
        """Validate the extracted subgraph.  Returns validation result dict."""
        graph_snapshot = self._dg.get_doc_subgraph(document_id)
        validation_rules = self._retriever.get_validation_rules(domain)

        input_summary = (
            f"Validate extracted graph for {document_type} ({domain}): "
            f"{len(graph_snapshot['nodes'])} entities, "
            f"{len(graph_snapshot['edges'])} relationships"
        )

        result = self._call(
            VALIDATION_AGENT.format(
                validation_rules=validation_rules,
                schema=json.dumps(schema, indent=2),
                graph_snapshot=json.dumps(graph_snapshot, indent=2)[:4000],
                document_type=document_type,
                domain=domain,
            ),
            input_summary,
        )

        passes = result.get("passes_validation", False)
        score = result.get("overall_quality_score", 0.0)

        proposal = json.dumps({
            "score": score,
            "passes": passes,
            "issue_count": len(result.get("issues", [])),
            "summary": result.get("summary", ""),
        })
        decision = Decision(
            project_id=project_id,
            document_id=document_id,
            decision_type="validation_rule",
            input_summary=input_summary,
            assistant_proposal=proposal,
            choice=proposal,
            rationale=result.get("summary", ""),
            confidence=score,
            outcome="success" if passes else "partial",
            convergence_driver="auto",
            metadata_source="generated",
        )
        decision = self._cg.save_decision(decision)
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id, role="assistant",
            content=proposal, turn_index=0,
        ))

        result["_decision_id"] = decision.id
        return result
