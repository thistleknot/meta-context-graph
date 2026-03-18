# Meta Context Graph

> *It's the difference between your AI starting every project as an intern and starting every project as someone who's already done it ten times.*

Inspired by **[Meta Knowledge Graphs (Context Graphs)](https://medium.com/@firattekiner/meta-knowledge-graphs-31e5aa4f35c8)** by [Firat Tekiner](https://medium.com/@firattekiner).

---

## The Problem

Every time your team starts a new AI project, it starts from zero.

The AI doesn't remember that last quarter you already figured out that "Provider" means the vendor in your contracts, not the regulatory entity. It doesn't remember the schema your best engineer designed that hit 94% accuracy. It doesn't remember the correction your domain expert made that saved three days of rework.

That knowledge lives in Slack threads, someone's memory, and a Confluence page nobody reads. When they leave, it leaves with them.

**You keep paying the "first project" tax on every project.**

---

## What This Does

It gives your AI agents a memory that compounds.

Every decision an agent makes — what schema to use, how to classify a document, which two records refer to the same entity — gets stored alongside who validated it, whether it worked, and any human corrections applied. The next project starts from that accumulated knowledge instead of scratch.

Three things happen over time:

| | Without MCG | With MCG |
|---|---|---|
| **Accuracy** | Same mistakes repeated | Corrections become permanent rules |
| **Speed** | Every project starts fresh | Project 10 reuses what worked on 1–9 |
| **Knowledge** | Walks out the door | Stays in the graph |

---

## A Concrete Example

Your team processes legal contracts to build a knowledge graph of parties, obligations, and deadlines.

**Project 1** — the agent guesses at the schema, makes disambiguation mistakes, takes a week to tune.

Your lawyer notices the agent keeps misclassifying "Provider." She runs:

```bash
mcg correct
```

She sees a list of recent decisions the agent made and picks the one that's wrong:

```
┌──────────────────────────────────────── Recent Decisions ─────────────────────────────────────────┐
│  #  │ ID       │ Type          │ Choice (preview)                              │ Outcome          │
│  1  │ b9e4d0…  │ schema_choice │ Party, Provider, Obligation, Clause...        │ unknown          │
│  2  │ a3f2c1…  │ entity_merge  │ merge: Provider / Provider Inc               │ unknown          │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘

Select decision # to correct: 1

Current choice: {"entity_types": [{"name": "Provider", "description":
  "A party providing services or subject to regulation"}]}

Enter corrected choice: Provider means the vendor/contractor, never the regulatory body

Rationale: In our contracts Provider is always the party supplying services under
the SOW. Regulatory meaning does not apply here.

Your name: sarah.chen
```

The system records the correction. It automatically creates a pending rule:

> *"Prefer 'Provider = vendor/contractor' over 'Provider = service or regulatory entity' — In our contracts Provider is always the party supplying services"*

A team lead runs `mcg review` to confirm it. From that point on, every agent that processes a legal contract reads this rule before it starts.

**Project 3** — a new analyst with no legal background runs:

```bash
mcg process new_contract.pdf --domain legal
```

The agent already knows the right schema, already knows what "Provider" means in your org, already knows which entity pairs to watch for. The analyst gets a clean result in an hour that would have taken a week to tune without Sarah's knowledge.

---

## Quickstart

### Prerequisites

- Python 3.11+
- One of: Anthropic API key **or** [Copilot proxy](https://github.com/hazeruno/copilot-proxy) running locally

### Install

```bash
git clone <this-repo>
cd meta-context-graph

# With Anthropic
pip install -e ".[anthropic]"
export ANTHROPIC_API_KEY=sk-ant-...

# With GitHub Copilot proxy (runs on localhost:8069)
pip install -e ".[openai]"
export MCG_LLM_PROVIDER=openai
export MCG_BASE_URL=http://127.0.0.1:8069/v1
export MCG_MODEL=gpt-4.1
export MCG_API_KEY=dummy-key
```

### Process a document

```bash
mcg process contract.pdf --domain legal --project acme-q1
```

This runs the full agent pipeline: classify → design schema → extract entities → resolve duplicates → validate → capture learnings.

### See what was learned

```bash
mcg stats
```

```
┌─────────────────────────────── Context Graph Statistics ───────────────────────────────┐
│ Active Projects            │  3  │
│ Documents Processed        │ 12  │
│ KG Entities                │ 847 │
│ KG Relationships           │ 312 │
│ Total Decisions            │ 203 │
│ Successful Decisions       │ 178 │
│ User Overrides (corrections)│  14 │
│ Active Patterns            │   8 │
│ Tribal Knowledge Items     │  22 │
│ Pending TK Candidates      │   3 │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### Ask a question across everything processed

```bash
mcg query "what entity types does the legal domain use and why were they chosen?"
```

### Correct a decision

```bash
mcg correct
# interactive — browse recent decisions, override, add rationale
```

### Approve pending rules

```bash
mcg review
# review auto-generated tribal knowledge candidates from corrections
```

### Upvote a good decision

```bash
mcg upvote b9e4d0
```

---

## Programmatic API

For use inside your own agents or pipelines. No LLM required for tracing — pure database operations.

```python
from mcg.session import KnowledgeSession

with KnowledgeSession(project="acme-contracts", domain="legal") as session:

    # Before you act: retrieve what worked before
    context = session.retrieve("schema for SOW documents")
    # → returns proven_schemas, patterns, tribal_knowledge, similar_projects

    # After you act: record what you decided
    trace_id = session.trace(
        step="schema_choice",
        input_summary="Design schema for vendor SOW",
        assistant_proposal="Party, Provider, Obligation",
        choice="Party, Provider, Obligation, Clause, Date",
        rationale="Added Date for deadline tracking",
        confidence=0.88,
    )

    # Human says it was right
    session.upvote(trace_id)

    # Human corrects it
    session.correct(
        trace_id,
        corrected_choice="Party, Vendor, Obligation, Clause, Date",
        rationale="Use Vendor not Provider to avoid regulatory ambiguity",
    )
    # → automatically creates a TribalKnowledge candidate from the delta

    # See pending rules awaiting review
    candidates = session.pending_candidates()
```

---

## How the Memory Works

There are two graphs stored side by side in a local SQLite database:

**Domain Knowledge Graph** — *what exists*
Entities and relationships extracted from your documents. Parties, obligations, dates, contracts.

**Context Graph** — *how and why it was built*
Every decision the agents made, who validated it, what was corrected, and what patterns emerged. This is the memory layer.

The context graph is organised in four layers, from most specific to most general:

```
L4  Project/runtime     "This batch uses legacy naming from 2019"
L3  Organisation        "Provider means vendor in our contracts"
L2  Industry            "'Provider' has regulatory meaning in healthcare"
L1  Universal           "Dates should be ISO 8601 format"
```

When an agent needs guidance, it reads L4 first and falls back toward L1. A new project in the legal domain automatically inherits your organisation's naming conventions and any industry standards you've captured — without anyone configuring it.

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `MCG_LLM_PROVIDER` | `anthropic` | `anthropic` or `openai` |
| `MCG_MODEL` | `claude-sonnet-4-6` | Model name |
| `MCG_BASE_URL` | `http://127.0.0.1:8069/v1` | Base URL for OpenAI-compatible providers |
| `MCG_API_KEY` | `dummy-key` | API key (use `dummy-key` for Copilot proxy) |
| `MCG_DB` | `~/.mcg/mcg.db` | Path to the SQLite database |

---

## The Compounding Effect

```
Project 1:  Agent + zero context       → 1 week to tune
Project 3:  Agent + 2 projects memory  → 2 days
Project 10: Agent + 9 projects memory  → hours
```

Every correction improves future extractions. Every successful schema becomes a starting point. Every captured rule is one less thing the next agent — or the next team member — has to figure out.

*The best time to start capturing decisions was your first project. The second best time is now.*

---

## Acknowledgements

This project is an implementation of the architecture described in **[Meta Knowledge Graphs (Context Graphs)](https://medium.com/@firattekiner/meta-knowledge-graphs-31e5aa4f35c8)** by [Firat Tekiner](https://medium.com/@firattekiner). The closing line above is his. The core ideas — layered context, decision traces, tribal knowledge extraction from correction deltas — all originate from that article.
