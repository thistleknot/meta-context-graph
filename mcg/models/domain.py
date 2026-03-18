"""Domain knowledge graph models — the 'what exists' layer."""

from __future__ import annotations
import uuid
from typing import Any, Optional
from pydantic import BaseModel, Field


class KGNode(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    label: str                                    # entity type, e.g. Person, Organization
    name: str                                     # canonical surface form
    properties: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 1.0
    source_doc_id: Optional[str] = None
    schema_version: str = "1.0"
    is_merged_into: Optional[str] = None          # id of the surviving node after merge


class KGEdge(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    from_node_id: str
    to_node_id: str
    relationship_type: str                        # SCREAMING_SNAKE_CASE
    properties: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 1.0
    source_doc_id: Optional[str] = None


class ExtractionResult(BaseModel):
    entities: list[dict[str, Any]]
    relationships: list[dict[str, Any]]
    edge_cases: list[str] = Field(default_factory=list)
    extraction_notes: str = ""
