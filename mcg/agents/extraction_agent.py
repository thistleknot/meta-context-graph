"""Extraction Agent: pulls entities and relationships from text chunks."""

from __future__ import annotations

import json

from mcg.agents.base import BaseAgent, LLMProvider
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.db.domain_graph import DomainGraph
from mcg.models.context import Decision, DialogueTurn
from mcg.models.domain import KGEdge, KGNode
from mcg.prompts.templates import EXTRACTION_AGENT


class ExtractionAgent(BaseAgent):
    name = "extraction_agent"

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
        schema: dict,
        chunks: list[str],
    ) -> tuple[list[KGNode], list[KGEdge], list[str]]:
        """Extract entities and relationships from all chunks.

        Returns (nodes, edges, decision_ids).
        """
        extraction_context = self._retriever.get_extraction_context(
            domain, project_id
        )
        schema_str = json.dumps(schema, indent=2)
        all_nodes: list[KGNode] = []
        all_edges: list[KGEdge] = []
        decision_ids: list[str] = []
        all_edge_cases: list[str] = []

        for i, chunk in enumerate(chunks):
            input_summary = f"Extract entities from chunk {i + 1}/{len(chunks)}"
            result = self._call(
                EXTRACTION_AGENT.format(
                    schema=schema_str,
                    extraction_context=extraction_context,
                    chunk=chunk,
                ),
                input_summary,
            )

            # Persist extracted nodes
            chunk_nodes: dict[str, str] = {}   # name → node_id
            for ent in result.get("entities", []):
                node = KGNode(
                    label=ent.get("type", "Unknown"),
                    name=ent.get("name", ""),
                    properties=ent.get("properties", {}),
                    confidence=ent.get("confidence", 0.5),
                    source_doc_id=document_id,
                )
                self._dg.create_node(node)
                all_nodes.append(node)
                chunk_nodes[node.name] = node.id

            for rel in result.get("relationships", []):
                from_id = chunk_nodes.get(rel.get("from_name", ""))
                to_id = chunk_nodes.get(rel.get("to_name", ""))
                if from_id and to_id:
                    edge = KGEdge(
                        from_node_id=from_id,
                        to_node_id=to_id,
                        relationship_type=rel.get("type", "RELATED_TO"),
                        properties=rel.get("properties", {}),
                        confidence=rel.get("confidence", 0.5),
                        source_doc_id=document_id,
                    )
                    self._dg.create_edge(edge)
                    all_edges.append(edge)

            edge_cases = result.get("edge_cases", [])
            all_edge_cases.extend(edge_cases)

            # Save decision trace
            proposal = json.dumps({
                "entity_count": len(result.get("entities", [])),
                "relationship_count": len(result.get("relationships", [])),
                "edge_cases": edge_cases,
                "notes": result.get("extraction_notes", ""),
            })
            decision = Decision(
                project_id=project_id,
                document_id=document_id,
                decision_type="extraction_strategy",
                input_summary=input_summary,
                assistant_proposal=proposal,
                choice=proposal,
                rationale=result.get("extraction_notes", ""),
                confidence=0.8,
                outcome="unknown",
                convergence_driver="auto",
                metadata_source="generated",
            )
            decision = self._cg.save_decision(decision)
            self._cg.save_dialogue_turn(DialogueTurn(
                decision_id=decision.id, role="assistant",
                content=proposal, turn_index=0,
            ))
            decision_ids.append(decision.id)

        return all_nodes, all_edges, decision_ids
