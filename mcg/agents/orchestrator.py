"""Orchestrator: sequences the agent brigade and manages the run lifecycle."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from mcg.agents.base import LLMProvider, build_provider
from mcg.agents.document_agent import DocumentAgent
from mcg.agents.extraction_agent import ExtractionAgent
from mcg.agents.feedback_agent import FeedbackAgent
from mcg.agents.resolution_agent import ResolutionAgent
from mcg.agents.schema_agent import SchemaAgent
from mcg.agents.validation_agent import ValidationAgent
from mcg.context.retrieval import ContextRetriever
from mcg.db.context_graph import ContextGraph
from mcg.db.database import Database
from mcg.db.domain_graph import DomainGraph
from mcg.models.context import Document, ProcessingResult, Project
from mcg import config


def _read_file(path: Path) -> str:
    """Read text content from .txt, .md, or .json files."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            import pypdf
            reader = pypdf.PdfReader(str(path))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except ImportError:
            return path.read_text(encoding="utf-8", errors="replace")
    return path.read_text(encoding="utf-8", errors="replace")


def _chunk_text(text: str, size: int = config.CHUNK_SIZE,
                overlap: int = config.CHUNK_OVERLAP) -> list[str]:
    """Split text into overlapping character chunks."""
    chunks = []
    start = 0
    while start < len(text):
        end = start + size
        chunks.append(text[start:end])
        start += size - overlap
    return chunks


class Orchestrator:
    """Sequences the full kitchen-brigade pipeline for one document."""

    def __init__(
        self,
        db_path: str | Path = config.DEFAULT_DB_PATH,
        provider: LLMProvider | None = None,
    ) -> None:
        self._db = Database(db_path)
        self._cg = ContextGraph(self._db)
        self._dg = DomainGraph(self._db)
        self._retriever = ContextRetriever(self._cg, self._dg)
        prov = provider or build_provider()

        self._doc_agent = DocumentAgent(self._cg, self._retriever, prov)
        self._schema_agent = SchemaAgent(self._cg, self._retriever, prov)
        self._extract_agent = ExtractionAgent(self._cg, self._dg, self._retriever, prov)
        self._resolve_agent = ResolutionAgent(self._cg, self._dg, self._retriever, prov)
        self._validate_agent = ValidationAgent(self._cg, self._dg, self._retriever, prov)
        self._feedback_agent = FeedbackAgent(self._cg, self._retriever, prov)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process(
        self,
        file_path: str | Path,
        project_name: str | None = None,
        domain: str = "general",
    ) -> ProcessingResult:
        """Run the full brigade on a single file."""
        path = Path(file_path)
        content = _read_file(path)
        content_hash = hashlib.sha256(content.encode()).hexdigest()

        # Idempotent: skip already-processed documents
        if self._cg.doc_exists(content_hash):
            raise ValueError(
                f"Document '{path.name}' (hash {content_hash[:8]}…) "
                f"was already processed. Use --force to reprocess."
            )

        # Bootstrap project
        name = project_name or path.stem
        project = self._cg.upsert_project(Project(name=name, domain=domain))
        doc = self._cg.create_document(Document(
            project_id=project.id,
            file_path=str(path),
            file_name=path.name,
            content_hash=content_hash,
            status="processing",
        ))

        all_decision_ids: list[str] = []

        try:
            # -- Step 1: Document classification --------------------------
            classification = self._doc_agent.run(
                project.id, doc.id,
                document_sample=content[:config.DOC_SAMPLE_SIZE],
                domain=domain,
            )
            all_decision_ids.append(classification.get("_decision_id", ""))
            doc_type = classification.get("document_type", "other")
            detected_domain = classification.get("domain", domain)
            chunking = classification.get("chunking_strategy", "sliding_window_1024")

            self._cg.update_document(
                doc.id,
                document_type=doc_type,
                domain=detected_domain,
                classification_conf=classification.get("classification_confidence", 0.0),
                status="processing",
            )

            # -- Step 2: Schema design ------------------------------------
            schema_result = self._schema_agent.run(
                project.id, doc.id, doc_type, detected_domain
            )
            all_decision_ids.append(schema_result.get("_decision_id", ""))

            # -- Step 3: Extraction ----------------------------------------
            chunk_size = {
                "sliding_window_512": 512,
                "sliding_window_1024": 1024,
                "paragraph": config.CHUNK_SIZE,
                "section": config.CHUNK_SIZE * 2,
            }.get(chunking, config.CHUNK_SIZE)
            chunks = _chunk_text(content, size=chunk_size)

            nodes, edges, extract_ids = self._extract_agent.run(
                project.id, doc.id, detected_domain, schema_result, chunks
            )
            all_decision_ids.extend(extract_ids)

            self._cg.update_document(doc.id, chunk_count=len(chunks))

            # -- Step 4: Resolution ----------------------------------------
            resolve_ids = self._resolve_agent.run(
                project.id, doc.id, detected_domain
            )
            all_decision_ids.extend(resolve_ids)

            # -- Step 5: Validation ----------------------------------------
            validation = self._validate_agent.run(
                project.id, doc.id, detected_domain, doc_type, schema_result
            )
            all_decision_ids.append(validation.get("_decision_id", ""))

            # -- Step 6: Feedback & learning --------------------------------
            feedback = self._feedback_agent.run(
                project.id, detected_domain,
                [d for d in all_decision_ids if d],
                validation,
            )

            # Mark document complete
            self._cg.update_document(doc.id, status="completed")
            self._db.log_audit(
                "processing_complete", "document", doc.id,
                agent_name="orchestrator",
                details={
                    "nodes": len(nodes),
                    "edges": len(edges),
                    "decisions": len(all_decision_ids),
                    "validation_score": validation.get("overall_quality_score", 0.0),
                    "session_summary": feedback.get("session_summary", ""),
                },
            )

            return ProcessingResult(
                doc_id=doc.id,
                project_id=project.id,
                document_type=doc_type,
                domain=detected_domain,
                node_count=len(nodes),
                edge_count=len(edges),
                decision_count=len([d for d in all_decision_ids if d]),
                validation_score=validation.get("overall_quality_score", 0.0),
                passes_validation=validation.get("passes_validation", False),
                issues=validation.get("issues", []),
            )

        except Exception:
            self._cg.update_document(doc.id, status="failed")
            raise

    def query(self, question: str, project_name: str | None = None) -> str:
        """Answer a natural language question using both graphs."""
        from mcg.agents.base import build_provider
        from mcg.prompts.templates import QUERY_AGENT

        # KG results: simple name keyword search
        words = [w for w in question.lower().split() if len(w) > 3]
        kg_nodes = []
        for word in words[:5]:
            rows = self._db.fetchall(
                "SELECT id, label, name, confidence FROM kg_nodes "
                "WHERE LOWER(name) LIKE ? AND is_merged_into IS NULL LIMIT 10",
                (f"%{word}%",),
            )
            kg_nodes.extend([dict(r) for r in rows])

        # Context results: relevant decisions + tribal knowledge
        project_id = None
        if project_name:
            projects = self._cg.list_projects()
            match = next((p for p in projects if p["name"] == project_name), None)
            if match:
                project_id = match["id"]

        tk = self._cg.get_tribal_knowledge(project_id=project_id)
        decisions = (
            self._cg.get_recent_decisions_for_project(project_id, 20)
            if project_id else []
        )

        prov = build_provider()
        from mcg.agents.base import _extract_json
        response = prov.complete(
            QUERY_AGENT.format(
                kg_results=json.dumps(kg_nodes[:20], indent=2),
                context_results=json.dumps({
                    "tribal_knowledge": [t["text"] for t in tk[:10]],
                    "recent_decisions": [
                        {
                            "type": d["decision_type"],
                            "choice_preview": str(d["choice"])[:100],
                            "outcome": d["outcome"],
                            "driver": d.get("convergence_driver", "auto"),
                        }
                        for d in decisions[:10]
                    ],
                }, indent=2),
                question=question,
            ),
            question,
            json_mode=False,
        )
        return response

    @property
    def stats(self) -> dict:
        return self._cg.get_stats()

    @property
    def context_graph(self) -> ContextGraph:
        return self._cg
