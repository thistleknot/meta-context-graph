"""Layered context retrieval — feeds prompt context to each agent.

Implements the L4 → L3 → L2 → L1 precedence order described in the article:
most specific rule wins; fall back to more general when nothing specific exists.
"""

from __future__ import annotations

import json

from mcg.db.context_graph import ContextGraph
from mcg.db.domain_graph import DomainGraph


class ContextRetriever:
    def __init__(self, cg: ContextGraph, dg: DomainGraph) -> None:
        self._cg = cg
        self._dg = dg

    # ------------------------------------------------------------------
    # Per-agent context methods (each returns a formatted string block)
    # ------------------------------------------------------------------

    def get_document_context(
        self, domain: str, project_id: str
    ) -> str:
        """Context for DocumentAgent: similar past projects."""
        projects = self._cg.list_projects(domain=domain)
        if not projects:
            return "No past projects found for this domain."
        lines = ["Similar past projects:"]
        for p in projects[:5]:
            lines.append(f"  - {p['name']} (id={p['id']}, domain={p['domain']})")
        return "\n".join(lines)

    def get_proven_schemas(self, domain: str) -> str:
        """Proven schema choices from past projects in this domain."""
        schemas = self._cg.get_proven_schemas(domain)
        if not schemas:
            return "No proven schemas found for this domain. Design from first principles."
        lines = ["Proven schema choices (most frequent first):"]
        for i, s in enumerate(schemas, 1):
            choice_preview = s["choice"][:300] if s["choice"] else ""
            lines.append(
                f"\n[{i}] Used {s['frequency']}x, avg_confidence={s['avg_confidence']:.2f}\n"
                f"  Rationale: {s['rationale']}\n"
                f"  Choice: {choice_preview}"
            )
        return "\n".join(lines)

    def get_patterns(
        self, pattern_type: str | None = None, domain: str | None = None
    ) -> str:
        """Reusable patterns from the pattern library, layered."""
        patterns = self._cg.get_patterns(pattern_type=pattern_type, domain=domain)
        if not patterns:
            return "No patterns found."
        lines = []
        for p in patterns[:10]:
            scope = {1: "universal", 2: "industry", 3: "org", 4: "project"}.get(
                p["context_layer"], "unknown"
            )
            lines.append(
                f"[{p['name']}] ({scope}) type={p['pattern_type']} "
                f"success_rate={p['success_rate']:.0%} uses={p['use_count']}\n"
                f"  {p['description']}\n"
                f"  data={json.dumps(p['pattern_data'])[:200]}"
            )
        return "\n\n".join(lines) if lines else "No patterns found."

    def get_tribal_knowledge(
        self, domain: str | None = None, project_id: str | None = None
    ) -> str:
        """Tribal knowledge, most specific layer first."""
        items = self._cg.get_tribal_knowledge(domain=domain, project_id=project_id)
        if not items:
            return "No tribal knowledge found."
        lines = [f"[{i['scope'].upper()}] [{i['category']}] {i['text']}" for i in items[:20]]
        return "\n".join(lines)

    def get_extraction_context(self, domain: str, project_id: str) -> str:
        """Disambiguation rules + extraction patterns for the extraction agent."""
        tk = self.get_tribal_knowledge(domain=domain, project_id=project_id)
        patterns = self.get_patterns(pattern_type="extraction", domain=domain)
        return f"=== Tribal Knowledge ===\n{tk}\n\n=== Extraction Patterns ===\n{patterns}"

    def get_disambiguation_rules(
        self, domain: str, project_id: str
    ) -> str:
        """Disambiguation-category tribal knowledge for the resolution agent."""
        items = self._cg.get_tribal_knowledge(domain=domain, project_id=project_id)
        rules = [i for i in items if i["category"] == "disambiguation"]
        if not rules:
            return "No disambiguation rules found."
        return "\n".join(f"- {r['text']}" for r in rules[:30])

    def get_past_resolutions(self, domain: str) -> str:
        resolutions = self._cg.get_past_resolutions(domain)
        if not resolutions:
            return "No past resolutions."
        lines = []
        for r in resolutions[:15]:
            try:
                choice = json.loads(r["choice"])
                desc = json.dumps(choice)[:200]
            except Exception:
                desc = str(r["choice"])[:200]
            lines.append(
                f"- outcome={r['outcome']} confidence={r['confidence']:.2f}: {desc}"
            )
        return "\n".join(lines)

    def get_validation_rules(self, domain: str) -> str:
        patterns = self._cg.get_patterns(pattern_type="validation", domain=domain)
        tk = self._cg.get_tribal_knowledge(domain=domain)
        process_rules = [i for i in tk if i["category"] in ("process", "exception")]

        parts = []
        if patterns:
            pat_lines = [
                f"- [{p['name']}] {p['description']}" for p in patterns[:10]
            ]
            parts.append("Validation Patterns:\n" + "\n".join(pat_lines))
        if process_rules:
            rule_lines = [f"- {r['text']}" for r in process_rules[:10]]
            parts.append("Process Rules:\n" + "\n".join(rule_lines))
        return "\n\n".join(parts) if parts else "Use universal best practices."

    def get_existing_patterns_summary(self) -> str:
        patterns = self._cg.get_patterns()
        if not patterns:
            return "No existing patterns."
        return "\n".join(
            f"- [{p['id']}] {p['name']} ({p['pattern_type']})" for p in patterns
        )
