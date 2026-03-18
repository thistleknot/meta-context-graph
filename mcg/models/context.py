"""Context graph models — the 'how and why' memory layer."""

from __future__ import annotations
import uuid
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class Project(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    domain: str                                   # legal, healthcare, finance, …
    description: Optional[str] = None
    status: str = "active"                        # active | completed | archived
    schema_version: str = "1.0"


class Document(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str
    file_path: str
    file_name: str
    document_type: Optional[str] = None
    domain: Optional[str] = None
    classification_conf: float = 0.0
    content_hash: Optional[str] = None
    chunk_count: int = 0
    status: str = "pending"                       # pending | processing | completed | failed


# convergence_driver — how did assistant_proposal become the final choice?
#   auto                     agent decided, no human; trust = confidence score
#   user_override            agent proposed X, user said Y; X is an antipattern candidate
#   mutual                   agent proposed X, user refined to X'; X' > both alone
#   assistant_validated      user proposed, agent confirmed; high trust signal
#   assistant_self_corrected agent revised its own proposal before convergence
ConvergenceDriver = Literal[
    "auto", "user_override", "mutual",
    "assistant_validated", "assistant_self_corrected",
]


class Decision(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    project_id: str
    document_id: Optional[str] = None
    # decision_type: schema_choice | classification | extraction_strategy |
    #                entity_merge | validation_rule | resolution_strategy
    decision_type: str
    input_summary: str
    assistant_proposal: Optional[str] = None      # what the agent first suggested
    choice: str                                   # converged final decision (JSON or text)
    rationale: Optional[str] = None
    alternatives_considered: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    outcome: str = "unknown"                      # success | failure | partial | unknown | corrected
    convergence_driver: ConvergenceDriver = "auto"
    upvotes: int = 0
    user_override: Optional[str] = None
    metadata_source: str = "generated"            # user_provided | system_inferred | integrated | generated
    schema_version: str = "1.0"


class DialogueTurn(BaseModel):
    """One turn in the user↔assistant dialogue that produced a decision."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    decision_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    turn_index: int = 0


class TKCandidate(BaseModel):
    """Tribal knowledge candidate derived from a correction delta.

    When assistant_proposal differs from the converged choice, the gap
    is extracted as a candidate rule for FeedbackAgent review.
    Approved candidates are promoted to full TribalKnowledge rows.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    decision_id: str
    text: str                                     # self-contained rule derived from delta
    category: str = "disambiguation"              # terminology | disambiguation | convention | exception
    domain: Optional[str] = None
    status: str = "pending"                       # pending | approved | rejected
    reviewed_by: Optional[str] = None


class Pattern(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: str
    pattern_type: str                             # schema | extraction | resolution | validation
    pattern_data: dict[str, Any] = Field(default_factory=dict)
    applicable_domains: list[str] = Field(default_factory=list)
    success_rate: float = 0.0
    use_count: int = 0
    context_layer: int = 1                        # 1=universal 2=industry 3=org 4=project
    domain: Optional[str] = None
    project_id: Optional[str] = None
    is_active: bool = True


class TribalKnowledge(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    text: str
    category: str                                 # terminology | disambiguation | convention | exception | process
    source: Optional[str] = None
    metadata_source: str = "user_provided"
    domain: Optional[str] = None
    context_layer: int = 3
    project_id: Optional[str] = None
    is_active: bool = True


class Correction(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    decision_id: str
    corrected_by: str
    original_choice: str
    corrected_choice: str
    correction_rationale: Optional[str] = None


class ProcessingResult(BaseModel):
    doc_id: str
    project_id: str
    document_type: str = "unknown"
    domain: str = "unknown"
    node_count: int = 0
    edge_count: int = 0
    decision_count: int = 0
    validation_score: float = 0.0
    passes_validation: bool = False
    issues: list[dict[str, Any]] = Field(default_factory=list)
