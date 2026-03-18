"""CRUD operations for the domain knowledge graph (kg_nodes, kg_edges)."""

from __future__ import annotations

import json
from typing import Any

from mcg.db.database import Database
from mcg.models.domain import KGEdge, KGNode


class DomainGraph:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Node operations
    # ------------------------------------------------------------------

    def create_node(self, node: KGNode) -> KGNode:
        with self._db.transaction():
            self._db.execute(
                """
                INSERT INTO kg_nodes
                    (id, label, name, properties, confidence,
                     source_doc_id, schema_version, is_merged_into)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    node.id,
                    node.label,
                    node.name,
                    json.dumps(node.properties),
                    node.confidence,
                    node.source_doc_id,
                    node.schema_version,
                    node.is_merged_into,
                ),
            )
        return node

    def get_node(self, node_id: str) -> KGNode | None:
        row = self._db.fetchone(
            "SELECT * FROM kg_nodes WHERE id = ?", (node_id,)
        )
        return self._row_to_node(row) if row else None

    def get_nodes_by_label(self, label: str) -> list[KGNode]:
        rows = self._db.fetchall(
            "SELECT * FROM kg_nodes WHERE label = ? AND is_merged_into IS NULL",
            (label,),
        )
        return [self._row_to_node(r) for r in rows]

    def get_nodes_for_doc(self, doc_id: str) -> list[KGNode]:
        rows = self._db.fetchall(
            """SELECT * FROM kg_nodes
               WHERE source_doc_id = ? AND is_merged_into IS NULL""",
            (doc_id,),
        )
        return [self._row_to_node(r) for r in rows]

    def merge_nodes(
        self, absorbed_id: str, surviving_id: str, merged_name: str, merged_props: dict
    ) -> None:
        """Mark absorbed_id as merged into surviving_id; update survivor."""
        with self._db.transaction():
            self._db.execute(
                "UPDATE kg_nodes SET is_merged_into = ? WHERE id = ?",
                (surviving_id, absorbed_id),
            )
            self._db.execute(
                """UPDATE kg_nodes SET name = ?,
                   properties = ?,
                   updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                   WHERE id = ?""",
                (merged_name, json.dumps(merged_props), surviving_id),
            )
            # Re-point edges from absorbed to survivor
            self._db.execute(
                "UPDATE kg_edges SET from_node_id = ? WHERE from_node_id = ?",
                (surviving_id, absorbed_id),
            )
            self._db.execute(
                "UPDATE kg_edges SET to_node_id = ? WHERE to_node_id = ?",
                (surviving_id, absorbed_id),
            )

    # ------------------------------------------------------------------
    # Edge operations
    # ------------------------------------------------------------------

    def create_edge(self, edge: KGEdge) -> KGEdge:
        with self._db.transaction():
            self._db.execute(
                """
                INSERT INTO kg_edges
                    (id, from_node_id, to_node_id, relationship_type,
                     properties, confidence, source_doc_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    edge.id,
                    edge.from_node_id,
                    edge.to_node_id,
                    edge.relationship_type,
                    json.dumps(edge.properties),
                    edge.confidence,
                    edge.source_doc_id,
                ),
            )
        return edge

    def get_edges_for_doc(self, doc_id: str) -> list[KGEdge]:
        rows = self._db.fetchall(
            "SELECT * FROM kg_edges WHERE source_doc_id = ?", (doc_id,)
        )
        return [self._row_to_edge(r) for r in rows]

    # ------------------------------------------------------------------
    # Resolution helpers
    # ------------------------------------------------------------------

    def find_candidate_duplicates(
        self, project_id: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Return pairs of same-label nodes with similar names within a project."""
        rows = self._db.fetchall(
            """
            SELECT a.id AS a_id, a.label AS label, a.name AS a_name,
                   b.id AS b_id,                   b.name AS b_name
            FROM   kg_nodes a
            JOIN   kg_nodes b ON a.label = b.label AND a.id < b.id
            WHERE  a.is_merged_into IS NULL
              AND  b.is_merged_into IS NULL
              AND  EXISTS (SELECT 1 FROM documents da
                           WHERE da.id = a.source_doc_id
                             AND da.project_id = ?)
              AND  EXISTS (SELECT 1 FROM documents db
                           WHERE db.id = b.source_doc_id
                             AND db.project_id = ?)
              AND  LOWER(SUBSTR(a.name, 1, 5)) = LOWER(SUBSTR(b.name, 1, 5))
            LIMIT ?
            """,
            (project_id, project_id, limit),
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Subgraph snapshot for validation
    # ------------------------------------------------------------------

    def get_doc_subgraph(self, doc_id: str) -> dict[str, Any]:
        nodes = self.get_nodes_for_doc(doc_id)
        edges = self.get_edges_for_doc(doc_id)
        return {
            "nodes": [n.model_dump() for n in nodes],
            "edges": [e.model_dump() for e in edges],
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_node(row: Any) -> KGNode:
        d = dict(row)
        d["properties"] = json.loads(d.get("properties") or "{}")
        return KGNode(**{k: v for k, v in d.items() if k in KGNode.model_fields})

    @staticmethod
    def _row_to_edge(row: Any) -> KGEdge:
        d = dict(row)
        d["properties"] = json.loads(d.get("properties") or "{}")
        return KGEdge(**{k: v for k, v in d.items() if k in KGEdge.model_fields})
