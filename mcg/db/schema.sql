-- Meta Context Graph — SQLite DDL
-- Execute once on first connection via executescript()

PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- ================================================================
-- DOMAIN KNOWLEDGE GRAPH  (what exists)
-- ================================================================

CREATE TABLE IF NOT EXISTS kg_nodes (
    id              TEXT PRIMARY KEY,
    label           TEXT NOT NULL,
    name            TEXT NOT NULL,
    properties      TEXT NOT NULL DEFAULT '{}',
    confidence      REAL NOT NULL DEFAULT 1.0,
    source_doc_id   TEXT,
    schema_version  TEXT NOT NULL DEFAULT '1.0',
    is_merged_into  TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS kg_edges (
    id                  TEXT PRIMARY KEY,
    from_node_id        TEXT NOT NULL,
    to_node_id          TEXT NOT NULL,
    relationship_type   TEXT NOT NULL,
    properties          TEXT NOT NULL DEFAULT '{}',
    confidence          REAL NOT NULL DEFAULT 1.0,
    source_doc_id       TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (from_node_id) REFERENCES kg_nodes(id),
    FOREIGN KEY (to_node_id)   REFERENCES kg_nodes(id)
);

-- ================================================================
-- CONTEXT GRAPH  (how and why it was built)
-- ================================================================

CREATE TABLE IF NOT EXISTS projects (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    domain          TEXT NOT NULL,
    description     TEXT,
    status          TEXT NOT NULL DEFAULT 'active',
    schema_version  TEXT NOT NULL DEFAULT '1.0',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS documents (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL,
    file_path           TEXT NOT NULL,
    file_name           TEXT NOT NULL,
    document_type       TEXT,
    domain              TEXT,
    classification_conf REAL NOT NULL DEFAULT 0.0,
    content_hash        TEXT,
    chunk_count         INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'pending',
    processed_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (project_id) REFERENCES projects(id)
);

-- (:Decision) — episodic memory node
CREATE TABLE IF NOT EXISTS decisions (
    id                      TEXT PRIMARY KEY,
    project_id              TEXT NOT NULL,
    document_id             TEXT,
    decision_type           TEXT NOT NULL,
    input_summary           TEXT NOT NULL,
    -- assistant_proposal: what the agent first suggested
    assistant_proposal      TEXT,
    -- choice: the converged final decision (may differ from assistant_proposal)
    choice                  TEXT NOT NULL,
    rationale               TEXT,
    alternatives_considered TEXT NOT NULL DEFAULT '[]',
    confidence              REAL NOT NULL DEFAULT 0.0,
    outcome                 TEXT NOT NULL DEFAULT 'unknown',
    -- convergence_driver: how proposal → choice happened
    -- auto | user_override | mutual | assistant_validated | assistant_self_corrected
    convergence_driver      TEXT NOT NULL DEFAULT 'auto',
    upvotes                 INTEGER NOT NULL DEFAULT 0,
    user_override           TEXT,
    metadata_source         TEXT NOT NULL DEFAULT 'generated',
    schema_version          TEXT NOT NULL DEFAULT '1.0',
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (project_id)  REFERENCES projects(id),
    FOREIGN KEY (document_id) REFERENCES documents(id)
);

-- Dialogue turns: tracks user↔assistant back-and-forth that produced a decision
-- role: user | assistant | system
CREATE TABLE IF NOT EXISTS dialogue_turns (
    id            TEXT PRIMARY KEY,
    decision_id   TEXT NOT NULL,
    role          TEXT NOT NULL,
    content       TEXT NOT NULL,
    turn_index    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (decision_id) REFERENCES decisions(id)
);

-- Tribal knowledge candidates derived from correction deltas (proposal → convergence gap)
-- Reviewed by FeedbackAgent; approved ones become full tribal_knowledge rows
CREATE TABLE IF NOT EXISTS tk_candidates (
    id            TEXT PRIMARY KEY,
    decision_id   TEXT NOT NULL,
    text          TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'disambiguation',
    domain        TEXT,
    status        TEXT NOT NULL DEFAULT 'pending', -- pending | approved | rejected
    reviewed_by   TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (decision_id) REFERENCES decisions(id)
);

-- (:Pattern) — semantic + procedural memory
CREATE TABLE IF NOT EXISTS patterns (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    description         TEXT NOT NULL,
    pattern_type        TEXT NOT NULL,
    pattern_data        TEXT NOT NULL DEFAULT '{}',
    applicable_domains  TEXT NOT NULL DEFAULT '[]',
    success_rate        REAL NOT NULL DEFAULT 0.0,
    use_count           INTEGER NOT NULL DEFAULT 0,
    context_layer       INTEGER NOT NULL DEFAULT 1,
    domain              TEXT,
    project_id          TEXT,
    is_active           INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- (:TribalKnowledge) — semantic memory for org-specific facts
CREATE TABLE IF NOT EXISTS tribal_knowledge (
    id              TEXT PRIMARY KEY,
    text            TEXT NOT NULL,
    category        TEXT NOT NULL,
    source          TEXT,
    metadata_source TEXT NOT NULL DEFAULT 'user_provided',
    domain          TEXT,
    context_layer   INTEGER NOT NULL DEFAULT 3,
    project_id      TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (project_id) REFERENCES projects(id)
);

-- ================================================================
-- CONTEXT GRAPH EDGES
-- ================================================================

-- (:Decision)-[:BASED_ON]->(:Pattern)
CREATE TABLE IF NOT EXISTS decision_patterns (
    decision_id     TEXT NOT NULL,
    pattern_id      TEXT NOT NULL,
    relevance_score REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (decision_id, pattern_id),
    FOREIGN KEY (decision_id) REFERENCES decisions(id),
    FOREIGN KEY (pattern_id)  REFERENCES patterns(id)
);

-- (:Decision)-[:INFORMED_BY]->(:TribalKnowledge)
CREATE TABLE IF NOT EXISTS decision_tribal_knowledge (
    decision_id         TEXT NOT NULL,
    tribal_knowledge_id TEXT NOT NULL,
    PRIMARY KEY (decision_id, tribal_knowledge_id),
    FOREIGN KEY (decision_id)         REFERENCES decisions(id),
    FOREIGN KEY (tribal_knowledge_id) REFERENCES tribal_knowledge(id)
);

-- (:Decision)-[:PRECEDED_BY]->(:Decision)
CREATE TABLE IF NOT EXISTS decision_precedents (
    decision_id           TEXT NOT NULL,
    preceding_decision_id TEXT NOT NULL,
    similarity_score      REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (decision_id, preceding_decision_id),
    FOREIGN KEY (decision_id)            REFERENCES decisions(id),
    FOREIGN KEY (preceding_decision_id)  REFERENCES decisions(id)
);

-- ================================================================
-- CORRECTIONS & AUDIT
-- ================================================================

CREATE TABLE IF NOT EXISTS corrections (
    id                   TEXT PRIMARY KEY,
    decision_id          TEXT NOT NULL,
    corrected_by         TEXT NOT NULL,
    original_choice      TEXT NOT NULL,
    corrected_choice     TEXT NOT NULL,
    correction_rationale TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (decision_id) REFERENCES decisions(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type  TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    agent_name  TEXT,
    details     TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ================================================================
-- INDEXES — sub-100ms retrieval at scale
-- ================================================================

CREATE INDEX IF NOT EXISTS idx_decisions_project  ON decisions(project_id);
CREATE INDEX IF NOT EXISTS idx_decisions_type     ON decisions(decision_type);
CREATE INDEX IF NOT EXISTS idx_decisions_outcome  ON decisions(outcome);
CREATE INDEX IF NOT EXISTS idx_decisions_created  ON decisions(created_at);
CREATE INDEX IF NOT EXISTS idx_patterns_layer     ON patterns(context_layer);
CREATE INDEX IF NOT EXISTS idx_patterns_domain    ON patterns(domain);
CREATE INDEX IF NOT EXISTS idx_patterns_type      ON patterns(pattern_type);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_label     ON kg_nodes(label);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_name      ON kg_nodes(name);
CREATE INDEX IF NOT EXISTS idx_kg_edges_type      ON kg_edges(relationship_type);
CREATE INDEX IF NOT EXISTS idx_kg_edges_from      ON kg_edges(from_node_id);
CREATE INDEX IF NOT EXISTS idx_tk_domain          ON tribal_knowledge(domain);
CREATE INDEX IF NOT EXISTS idx_tk_layer           ON tribal_knowledge(context_layer);
CREATE INDEX IF NOT EXISTS idx_docs_project       ON documents(project_id);
CREATE INDEX IF NOT EXISTS idx_docs_hash          ON documents(content_hash);
CREATE INDEX IF NOT EXISTS idx_dialogue_decision  ON dialogue_turns(decision_id);
CREATE INDEX IF NOT EXISTS idx_tkcand_status      ON tk_candidates(status);
CREATE INDEX IF NOT EXISTS idx_tkcand_decision    ON tk_candidates(decision_id);
CREATE INDEX IF NOT EXISTS idx_decisions_driver   ON decisions(convergence_driver);
