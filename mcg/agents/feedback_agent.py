"""Feedback Agent: closes the learning loop by promoting patterns and
reviewing TK candidates derived from correction deltas.

This is the agent that makes the system compound over time.
"""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.models.context import Decision, DialogueTurn, Pattern, TribalKnowledge
from mcg.prompts.templates import FEEDBACK_AGENT
from mcg import config


class FeedbackAgent(BaseAgent):
    name = "feedback_agent"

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
        domain: str,
        all_decision_ids: list[str],
        validation_result: dict,
    ) -> dict:
        """Distil learnings from the run into reusable patterns and tribal knowledge.

        Also reviews pending TK candidates (from correction deltas) and
        promotes approved ones to confirmed tribal knowledge.
        Returns a summary dict.
        """
        # Gather inputs
        run_decisions = self._cg.get_recent_decisions_for_project(project_id, limit=100)
        existing_patterns_summary = self._retriever.get_existing_patterns_summary()
        pending_candidates = self._cg.get_pending_tk_candidates(domain=domain)
        passes = validation_result.get("passes_validation", False)

        # Build compact run summary for the prompt
        run_summary = json.dumps([
            {
                "id": d["id"],
                "type": d["decision_type"],
                "choice_preview": str(d["choice"])[:120],
                "outcome": d["outcome"],
                "convergence_driver": d.get("convergence_driver", "auto"),
                "upvotes": d.get("upvotes", 0),
            }
            for d in run_decisions
            if d["id"] in all_decision_ids
        ], indent=2)

        candidates_summary = json.dumps([
            {"id": c["id"], "text": c["text"], "category": c["category"]}
            for c in pending_candidates
        ], indent=2)

        input_summary = (
            f"Consolidate learnings from run: {len(all_decision_ids)} decisions, "
            f"validation={'pass' if passes else 'fail'}, "
            f"{len(pending_candidates)} TK candidates pending review"
        )

        result = self._call(
            FEEDBACK_AGENT.format(
                existing_patterns=existing_patterns_summary,
                pending_tk_candidates=candidates_summary,
                validation_result=json.dumps(validation_result, indent=2)[:2000],
                run_summary=run_summary,
            ),
            input_summary,
        )

        # --- Apply the feedback ---

        # 1. Promote patterns
        promoted_pattern_ids: list[str] = []
        for p_data in result.get("patterns_to_promote", []):
            pat = Pattern(
                name=p_data.get("name", "unnamed"),
                description=p_data.get("description", ""),
                pattern_type=p_data.get("pattern_type", "schema"),
                pattern_data=p_data.get("pattern_data", {}),
                applicable_domains=p_data.get("applicable_domains", [domain]),
                success_rate=1.0 if passes else 0.5,
                use_count=1,
                context_layer=p_data.get("context_layer", 2),
                domain=domain,
            )
            saved_pat = self._cg.upsert_pattern(pat)
            promoted_pattern_ids.append(saved_pat.id)

        # 2. Capture tribal knowledge
        for tk_data in result.get("tribal_knowledge_to_capture", []):
            self._cg.save_tribal_knowledge(TribalKnowledge(
                text=tk_data.get("text", ""),
                category=tk_data.get("category", "convention"),
                source=self.name,
                metadata_source="generated",
                domain=tk_data.get("domain") or domain,
                context_layer=3,
                project_id=project_id,
            ))

        # 3. Review TK candidates (delta-derived from corrections)
        for review in result.get("tk_candidate_reviews", []):
            cid = review.get("candidate_id")
            verdict = review.get("verdict", "reject")
            if verdict == "approve":
                self._cg.approve_tk_candidate(
                    cid, reviewed_by=self.name, domain=domain
                )
            else:
                self._cg.reject_tk_candidate(cid, reviewed_by=self.name)

        # 4. Update decision outcomes
        for did in result.get("decisions_to_mark_success", []):
            self._cg.update_decision_outcome(did, "success")
        for did in result.get("decisions_to_mark_failure", []):
            self._cg.update_decision_outcome(did, "failure")

        # 5. Auto-mark all run decisions that weren't individually overridden
        # based on overall validation pass/fail
        bulk_outcome = "success" if passes else "partial"
        for did in all_decision_ids:
            d = self._cg.get_decision(did)
            if d and d["outcome"] == "unknown":
                self._cg.update_decision_outcome(did, bulk_outcome)

        # 6. Update pattern stats for any patterns used in this run
        if promoted_pattern_ids:
            self._cg.update_pattern_stats(promoted_pattern_ids, success=passes)

        # 7. Save a feedback decision trace
        summary = result.get("session_summary", "")
        proposal = json.dumps({
            "patterns_promoted": len(promoted_pattern_ids),
            "tk_captured": len(result.get("tribal_knowledge_to_capture", [])),
            "tk_reviews": len(result.get("tk_candidate_reviews", [])),
            "summary": summary,
        })
        decision = Decision(
            project_id=project_id,
            decision_type="feedback",
            input_summary=input_summary,
            assistant_proposal=proposal,
            choice=proposal,
            rationale=summary,
            confidence=0.9,
            outcome="success",
            convergence_driver="auto",
            metadata_source="generated",
        )
        decision = self._cg.save_decision(decision)
        self._cg.save_dialogue_turn(DialogueTurn(
            decision_id=decision.id, role="assistant",
            content=summary or proposal, turn_index=0,
        ))

        return {
            "session_summary": summary,
            "patterns_promoted": len(promoted_pattern_ids),
            "tk_captured": len(result.get("tribal_knowledge_to_capture", [])),
            "tk_candidates_reviewed": len(result.get("tk_candidate_reviews", [])),
        }
