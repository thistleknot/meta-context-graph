"""Meta Context Graph — institutional memory for AI knowledge graph agents.

Quick start (programmatic):
    from mcg.session import KnowledgeSession
    with KnowledgeSession(project="acme-contracts", domain="legal") as s:
        context = s.retrieve("schema for SOW documents")
        trace_id = s.trace("schema_choice", "Design schema for SOW", my_schema)
        s.upvote(trace_id)

Quick start (CLI):
    mcg process contract.pdf --domain legal
    mcg stats | mcg query "..." | mcg correct | mcg upvote <id> | mcg review
"""

__version__ = "0.1.0"
