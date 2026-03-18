"""CRUD operations for the context graph (decisions, patterns, tribal knowledge)."""

from __future__ import annotations

import json
from typing import Any

from mcg.db.database import Database
from mcg.models.context import (
    Correction, Decision, DialogueTurn, Pattern, Project, Document,
    TKCandidate, TribalKnowledge,
)


class ContextGraph:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------

    def upsert_project(self, project: Project) -> Project:
        existing = self._db.fetchone(
            "SELECT id FROM projects WHERE name = ? AND domain = ?",
            (project.name, project.domain),
        )
        if existing:
            project = Project(**{**project.model_dump(), "id": existing["id"]})
        else:
            with self._db.transaction():
                self._db.execute(
                    """INSERT INTO projects (id, name, domain, description, status)
                       VALUES (?, ?, ?, ?, ?)""",
                    (project.id, project.name, project.domain,
                     project.description, project.status),
                )
        return project

    def get_project(self, project_id: str) -> Project | None:
        row = self._db.fetchone(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        )
        return Project(**dict(row)) if row else None

    def list_projects(self, domain: str | None = None) -> list[dict]:
        if domain:
            rows = self._db.fetchall(
                "SELECT * FROM projects WHERE domain = ? AND status != 'archived'",
                (domain,),
            )
        else:
            rows = self._db.fetchall(
                "SELECT * FROM projects WHERE status != 'archived'"
            )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    def doc_exists(self, content_hash: str) -> bool:
        row = self._db.fetchone(
            "SELECT id FROM documents WHERE content_hash = ? AND status = 'completed'",
            (content_hash,),
        )
        return row is not None

    def create_document(self, doc: Document) -> Document:
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO documents
                       (id, project_id, file_path, file_name, content_hash, status)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (doc.id, doc.project_id, doc.file_path, doc.file_name,
                 doc.content_hash, doc.status),
            )
        return doc

    def update_document(self, doc_id: str, **fields) -> None:
        allowed = {"document_type", "domain", "classification_conf",
                   "chunk_count", "status"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        with self._db.transaction():
            self._db.execute(
                f"UPDATE documents SET {set_clause} WHERE id = ?",
                (*updates.values(), doc_id),
            )

    # ------------------------------------------------------------------
    # Decisions  (episodic memory)
    # ------------------------------------------------------------------

    def save_decision(self, decision: Decision) -> Decision:
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO decisions
                       (id, project_id, document_id, decision_type,
                        input_summary, assistant_proposal, choice, rationale,
                        alternatives_considered, confidence, outcome,
                        convergence_driver, upvotes,
                        metadata_source, schema_version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    decision.id,
                    decision.project_id,
                    decision.document_id,
                    decision.decision_type,
                    decision.input_summary,
                    decision.assistant_proposal,
                    decision.choice,
                    decision.rationale,
                    json.dumps(decision.alternatives_considered),
                    decision.confidence,
                    decision.outcome,
                    decision.convergence_driver,
                    decision.upvotes,
                    decision.metadata_source,
                    decision.schema_version,
                ),
            )
        return decision

    def update_decision_outcome(self, decision_id: str, outcome: str) -> None:
        with self._db.transaction():
            self._db.execute(
                "UPDATE decisions SET outcome = ? WHERE id = ?",
                (outcome, decision_id),
            )

    def mark_decisions_outcome(self, ids: list[str], outcome: str) -> None:
        for did in ids:
            self.update_decision_outcome(did, outcome)

    def get_decision(self, decision_id: str) -> dict | None:
        row = self._db.fetchone(
            "SELECT * FROM decisions WHERE id = ?", (decision_id,)
        )
        if not row:
            return None
        d = dict(row)
        d["alternatives_considered"] = json.loads(d.get("alternatives_considered") or "[]")
        return d

    def get_proven_schemas(self, domain: str, limit: int = 5) -> list[dict]:
        """SQL equivalent of the article's key Cypher query for schema reuse."""
        rows = self._db.fetchall(
            """
            SELECT d.choice, d.rationale,
                   COUNT(*)          AS frequency,
                   AVG(d.confidence) AS avg_confidence
            FROM   decisions d
            JOIN   projects  p ON d.project_id = p.id
            WHERE  p.domain        = ?
              AND  d.decision_type = 'schema_choice'
              AND  d.outcome       = 'success'
            GROUP  BY d.choice, d.rationale
            ORDER  BY frequency DESC, avg_confidence DESC
            LIMIT  ?
            """,
            (domain, limit),
        )
        return [dict(r) for r in rows]

    def get_past_resolutions(self, domain: str, limit: int = 20) -> list[dict]:
        rows = self._db.fetchall(
            """
            SELECT d.choice, d.rationale, d.confidence, d.outcome
            FROM   decisions d
            JOIN   projects  p ON d.project_id = p.id
            WHERE  p.domain        = ?
              AND  d.decision_type = 'entity_merge'
            ORDER  BY d.created_at DESC
            LIMIT  ?
            """,
            (domain, limit),
        )
        return [dict(r) for r in rows]

    def get_recent_decisions_for_project(
        self, project_id: str, limit: int = 50
    ) -> list[dict]:
        rows = self._db.fetchall(
            """SELECT * FROM decisions WHERE project_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (project_id, limit),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["alternatives_considered"] = json.loads(
                d.get("alternatives_considered") or "[]"
            )
            out.append(d)
        return out

    def link_decision_to_patterns(
        self, decision_id: str, pattern_ids: list[str]
    ) -> None:
        with self._db.transaction():
            for pid in pattern_ids:
                self._db.execute(
                    """INSERT OR IGNORE INTO decision_patterns
                           (decision_id, pattern_id)
                       VALUES (?, ?)""",
                    (decision_id, pid),
                )

    def link_decision_to_tribal_knowledge(
        self, decision_id: str, tk_ids: list[str]
    ) -> None:
        with self._db.transaction():
            for tid in tk_ids:
                self._db.execute(
                    """INSERT OR IGNORE INTO decision_tribal_knowledge
                           (decision_id, tribal_knowledge_id)
                       VALUES (?, ?)""",
                    (decision_id, tid),
                )

    # ------------------------------------------------------------------
    # Patterns  (semantic + procedural memory)
    # ------------------------------------------------------------------

    def upsert_pattern(self, pattern: Pattern) -> Pattern:
        existing = self._db.fetchone(
            "SELECT id FROM patterns WHERE name = ? AND pattern_type = ?",
            (pattern.name, pattern.pattern_type),
        )
        with self._db.transaction():
            if existing:
                self._db.execute(
                    """UPDATE patterns
                       SET description = ?, pattern_data = ?,
                           applicable_domains = ?, context_layer = ?,
                           domain = ?, is_active = 1,
                           updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                       WHERE id = ?""",
                    (
                        pattern.description,
                        json.dumps(pattern.pattern_data),
                        json.dumps(pattern.applicable_domains),
                        pattern.context_layer,
                        pattern.domain,
                        existing["id"],
                    ),
                )
                pattern = Pattern(**{**pattern.model_dump(), "id": existing["id"]})
            else:
                self._db.execute(
                    """INSERT INTO patterns
                           (id, name, description, pattern_type, pattern_data,
                            applicable_domains, success_rate, use_count,
                            context_layer, domain, project_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        pattern.id,
                        pattern.name,
                        pattern.description,
                        pattern.pattern_type,
                        json.dumps(pattern.pattern_data),
                        json.dumps(pattern.applicable_domains),
                        pattern.success_rate,
                        pattern.use_count,
                        pattern.context_layer,
                        pattern.domain,
                        pattern.project_id,
                    ),
                )
        return pattern

    def get_patterns(
        self, pattern_type: str | None = None, domain: str | None = None
    ) -> list[dict]:
        clauses = ["is_active = 1"]
        params: list[Any] = []
        if pattern_type:
            clauses.append("pattern_type = ?")
            params.append(pattern_type)
        if domain:
            clauses.append(
                "(domain = ? OR domain IS NULL OR applicable_domains LIKE ?)"
            )
            params += [domain, f'%"{domain}"%']
        where = " AND ".join(clauses)
        rows = self._db.fetchall(
            f"""SELECT * FROM patterns WHERE {where}
                ORDER BY context_layer DESC, success_rate DESC""",
            tuple(params),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["pattern_data"] = json.loads(d.get("pattern_data") or "{}")
            d["applicable_domains"] = json.loads(d.get("applicable_domains") or "[]")
            out.append(d)
        return out

    def update_pattern_stats(self, pattern_ids: list[str], success: bool) -> None:
        for pid in pattern_ids:
            row = self._db.fetchone(
                "SELECT use_count, success_rate FROM patterns WHERE id = ?", (pid,)
            )
            if not row:
                continue
            use_count = row["use_count"] + 1
            # Rolling average
            new_rate = (
                (row["success_rate"] * row["use_count"] + (1.0 if success else 0.0))
                / use_count
            )
            with self._db.transaction():
                self._db.execute(
                    """UPDATE patterns
                       SET use_count = ?, success_rate = ?,
                           updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                       WHERE id = ?""",
                    (use_count, new_rate, pid),
                )

    # ------------------------------------------------------------------
    # Tribal Knowledge  (semantic memory)
    # ------------------------------------------------------------------

    def save_tribal_knowledge(self, tk: TribalKnowledge) -> TribalKnowledge:
        # Deduplicate by exact text
        existing = self._db.fetchone(
            "SELECT id FROM tribal_knowledge WHERE text = ?", (tk.text,)
        )
        if existing:
            return TribalKnowledge(**{**tk.model_dump(), "id": existing["id"]})
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO tribal_knowledge
                       (id, text, category, source, metadata_source,
                        domain, context_layer, project_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    tk.id, tk.text, tk.category, tk.source,
                    tk.metadata_source, tk.domain,
                    tk.context_layer, tk.project_id,
                ),
            )
        return tk

    def get_tribal_knowledge(
        self, domain: str | None = None, project_id: str | None = None
    ) -> list[dict]:
        """Layered retrieval: L4 (project) → L3 (org/domain) → L2 (industry) → L1 (universal)."""
        rows = self._db.fetchall(
            """
            SELECT *,
                   CASE context_layer
                       WHEN 4 THEN 'project'
                       WHEN 3 THEN 'organisation'
                       WHEN 2 THEN 'industry'
                       ELSE        'universal'
                   END AS scope
            FROM   tribal_knowledge
            WHERE  is_active = 1
              AND (
                   (context_layer = 4 AND project_id = ?)
                OR (context_layer = 3 AND (domain = ? OR domain IS NULL))
                OR (context_layer = 2 AND (domain = ? OR domain IS NULL))
                OR  context_layer = 1
              )
            ORDER  BY context_layer DESC
            """,
            (project_id, domain, domain),
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Corrections
    # ------------------------------------------------------------------

    def save_correction(self, correction: Correction) -> Correction:
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO corrections
                       (id, decision_id, corrected_by, original_choice,
                        corrected_choice, correction_rationale)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    correction.id, correction.decision_id, correction.corrected_by,
                    correction.original_choice, correction.corrected_choice,
                    correction.correction_rationale,
                ),
            )
            self._db.execute(
                """UPDATE decisions
                   SET user_override = ?, outcome = 'corrected',
                       convergence_driver = 'user_override'
                   WHERE id = ?""",
                (correction.corrected_choice, correction.decision_id),
            )
        # Auto-create a TK candidate from the delta (proposal → correction)
        if correction.original_choice != correction.corrected_choice:
            rationale = correction.correction_rationale or ""
            delta_text = (
                f"Prefer '{correction.corrected_choice}' over "
                f"'{correction.original_choice}'"
                + (f" — {rationale}" if rationale else "")
            )
            self.save_tk_candidate(TKCandidate(
                decision_id=correction.decision_id,
                text=delta_text,
                category="disambiguation",
            ))
        return correction

    # ------------------------------------------------------------------
    # Dialogue turns  (user↔assistant provenance)
    # ------------------------------------------------------------------

    def save_dialogue_turn(self, turn: DialogueTurn) -> DialogueTurn:
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO dialogue_turns
                       (id, decision_id, role, content, turn_index)
                   VALUES (?, ?, ?, ?, ?)""",
                (turn.id, turn.decision_id, turn.role, turn.content, turn.turn_index),
            )
        return turn

    def get_dialogue(self, decision_id: str) -> list[dict]:
        rows = self._db.fetchall(
            """SELECT * FROM dialogue_turns
               WHERE decision_id = ?
               ORDER BY turn_index""",
            (decision_id,),
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Quality signals
    # ------------------------------------------------------------------

    def upvote_decision(self, decision_id: str) -> int:
        """Increment upvote count and return the new total."""
        with self._db.transaction():
            self._db.execute(
                "UPDATE decisions SET upvotes = upvotes + 1 WHERE id = ?",
                (decision_id,),
            )
        row = self._db.fetchone(
            "SELECT upvotes FROM decisions WHERE id = ?", (decision_id,)
        )
        return row["upvotes"] if row else 0

    # ------------------------------------------------------------------
    # TK candidates  (delta-derived tribal knowledge awaiting review)
    # ------------------------------------------------------------------

    def save_tk_candidate(self, candidate: TKCandidate) -> TKCandidate:
        # Deduplicate by text
        existing = self._db.fetchone(
            "SELECT id FROM tk_candidates WHERE text = ?", (candidate.text,)
        )
        if existing:
            return TKCandidate(**{**candidate.model_dump(), "id": existing["id"]})
        with self._db.transaction():
            self._db.execute(
                """INSERT INTO tk_candidates
                       (id, decision_id, text, category, domain, status)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (candidate.id, candidate.decision_id, candidate.text,
                 candidate.category, candidate.domain, candidate.status),
            )
        return candidate

    def get_pending_tk_candidates(
        self, domain: str | None = None
    ) -> list[dict]:
        if domain:
            rows = self._db.fetchall(
                """SELECT * FROM tk_candidates
                   WHERE status = 'pending' AND (domain = ? OR domain IS NULL)
                   ORDER BY created_at""",
                (domain,),
            )
        else:
            rows = self._db.fetchall(
                "SELECT * FROM tk_candidates WHERE status = 'pending' ORDER BY created_at"
            )
        return [dict(r) for r in rows]

    def approve_tk_candidate(
        self, candidate_id: str, reviewed_by: str, domain: str | None = None,
        project_id: str | None = None,
    ) -> TribalKnowledge | None:
        """Promote a pending TK candidate to a confirmed TribalKnowledge record."""
        row = self._db.fetchone(
            "SELECT * FROM tk_candidates WHERE id = ?", (candidate_id,)
        )
        if not row:
            return None
        with self._db.transaction():
            self._db.execute(
                "UPDATE tk_candidates SET status = 'approved', reviewed_by = ? WHERE id = ?",
                (reviewed_by, candidate_id),
            )
        tk = TribalKnowledge(
            text=row["text"],
            category=row["category"],
            source=reviewed_by,
            metadata_source="user_provided",
            domain=domain or row["domain"],
            context_layer=3,
            project_id=project_id,
        )
        return self.save_tribal_knowledge(tk)

    def reject_tk_candidate(self, candidate_id: str, reviewed_by: str) -> None:
        with self._db.transaction():
            self._db.execute(
                "UPDATE tk_candidates SET status = 'rejected', reviewed_by = ? WHERE id = ?",
                (reviewed_by, candidate_id),
            )

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_stats(self) -> dict:
        row = self._db.fetchone(
            """
            SELECT
                (SELECT COUNT(*) FROM projects WHERE status='active')
                    AS active_projects,
                (SELECT COUNT(*) FROM documents WHERE status='completed')
                    AS documents_processed,
                (SELECT COUNT(*) FROM kg_nodes WHERE is_merged_into IS NULL)
                    AS kg_entities,
                (SELECT COUNT(*) FROM kg_edges)
                    AS kg_relationships,
                (SELECT COUNT(*) FROM decisions)
                    AS total_decisions,
                (SELECT COUNT(*) FROM decisions WHERE outcome='success')
                    AS successful_decisions,
                (SELECT COUNT(*) FROM decisions WHERE convergence_driver='user_override')
                    AS user_overrides,
                (SELECT COUNT(*) FROM decisions WHERE upvotes > 0)
                    AS upvoted_decisions,
                (SELECT COUNT(*) FROM patterns WHERE is_active=1)
                    AS active_patterns,
                (SELECT COUNT(*) FROM tribal_knowledge WHERE is_active=1)
                    AS tribal_knowledge_items,
                (SELECT COUNT(*) FROM corrections)
                    AS total_corrections,
                (SELECT COUNT(*) FROM tk_candidates WHERE status='pending')
                    AS pending_tk_candidates
            """
        )
        return dict(row) if row else {}
