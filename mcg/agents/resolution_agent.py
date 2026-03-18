"""Resolution Agent: deduplicates entities using learned disambiguation rules."""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.db.domain_graph import DomainGraph
from mcg.models.context import Decision, DialogueTurn, TKCandidate, TribalKnowledge
from mcg.prompts.templates import RESOLUTION_AGENT


class ResolutionAgent(BaseAgent):
    name = "resolution_agent"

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
    ) -> list[str]:
        """Resolve duplicate entities.  Returns list of decision IDs."""
        candidates = self._dg.find_candidate_duplicates(project_id)
        if not candidates:
            return []

        disambiguation = self._retriever.get_disambiguation_rules(domain, project_id)
        past_resolutions = self._retriever.get_past_resolutions(domain)
        input_summary = (
            f"Resolve {len(candidates)} candidate duplicate pairs in {domain}"
        )

        result = self._call(
            RESOLUTION_AGENT.format(
                disambiguation_rules=disambiguation,
                past_resolutions=past_resolutions,
                candidate_pairs=json.dumps(candidates, indent=2),
            ),
            input_summary,
        )

        decision_ids: list[str] = []

        for merge_dec in result.get("merge_decisions", []):
            if merge_dec.get("decision") == "merge":
                self._dg.merge_nodes(
                    absorbed_id=merge_dec["entity_b_id"],
                    surviving_id=merge_dec["entity_a_id"],
                    merged_name=merge_dec.get("merged_name", ""),
                    merged_props=merge_dec.get("merged_props", {}),
                )

            proposal = json.dumps(merge_dec)
            needs_review = merge_dec.get("decision") == "flag_for_review"
            decision = Decision(
                project_id=project_id,
                document_id=document_id,
                decision_type="entity_merge",
                input_summary=input_summary,
                assistant_proposal=proposal,
                choice=proposal,
                rationale=merge_dec.get("rationale", ""),
                confidence=merge_dec.get("confidence", 0.0),
                outcome="unknown" if not needs_review else "flagged",
                convergence_driver="auto",
                metadata_source="generated",
            )
            decision = self._cg.save_decision(decision)
            self._cg.save_dialogue_turn(DialogueTurn(
                decision_id=decision.id, role="assistant",
                content=proposal, turn_index=0,
            ))
            decision_ids.append(decision.id)

        # Capture new tribal knowledge discovered during resolution
        for tk_item in result.get("new_tribal_knowledge", []):
            self._cg.save_tribal_knowledge(TribalKnowledge(
                text=tk_item.get("text", ""),
                category=tk_item.get("category", "disambiguation"),
                source=self.name,
                metadata_source="generated",
                domain=domain,
                context_layer=3,
            ))

        return decision_ids
