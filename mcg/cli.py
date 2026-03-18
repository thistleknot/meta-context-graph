"""mcg — Meta Context Graph CLI

Commands:
  process   Process a document through the full agent pipeline
  query     Ask a question answered by both the KG and context graph
  stats     Show system statistics
  correct   Correct a past decision (creates TK candidate from delta)
  upvote    Mark a decision as correct (quality signal)
  review    Review pending tribal-knowledge candidates from correction deltas
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from mcg import config

console = Console()


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group()
@click.option(
    "--db", default=str(config.DEFAULT_DB_PATH),
    envvar="MCG_DB", show_default=True,
    help="Path to the SQLite database file.",
)
@click.option(
    "--provider", default=config.LLM_PROVIDER,
    envvar="MCG_LLM_PROVIDER", show_default=True,
    type=click.Choice(["anthropic", "openai"]),
    help="LLM provider (openai covers Copilot proxy at MCG_BASE_URL).",
)
@click.pass_context
def cli(ctx: click.Context, db: str, provider: str) -> None:
    """Meta Context Graph — institutional memory for AI agents."""
    import os
    os.environ["MCG_LLM_PROVIDER"] = provider
    ctx.ensure_object(dict)
    ctx.obj["db"] = db


# ---------------------------------------------------------------------------
# process
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("file_path", type=click.Path(exists=True))
@click.option("--project", "-p", default=None, help="Project name (defaults to file stem).")
@click.option("--domain", "-d", default="general", show_default=True,
              help="Domain hint (legal, healthcare, finance, …).")
@click.pass_context
def process(ctx: click.Context, file_path: str, project: str | None, domain: str) -> None:
    """Process FILE_PATH through the full agent brigade."""
    from mcg.agents.orchestrator import Orchestrator

    db_path = ctx.obj["db"]
    console.print(f"\n[bold cyan]Processing[/bold cyan] {file_path}")
    console.print(f"  project=[yellow]{project or Path(file_path).stem}[/yellow]  "
                  f"domain=[yellow]{domain}[/yellow]  db=[dim]{db_path}[/dim]\n")

    try:
        orch = Orchestrator(db_path=db_path)
        with console.status("[bold green]Running agent brigade…"):
            result = orch.process(file_path, project_name=project, domain=domain)
    except ValueError as exc:
        console.print(f"[bold red]Skipped:[/bold red] {exc}")
        sys.exit(0)
    except Exception as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        raise

    # Results table
    table = Table(title="Processing Result", show_header=True)
    table.add_column("Field", style="cyan")
    table.add_column("Value")
    table.add_row("Document ID", result.doc_id)
    table.add_row("Project ID", result.project_id)
    table.add_row("Type", result.document_type)
    table.add_row("Domain", result.domain)
    table.add_row("KG Entities", str(result.node_count))
    table.add_row("KG Relationships", str(result.edge_count))
    table.add_row("Decisions Logged", str(result.decision_count))
    table.add_row(
        "Validation",
        f"[green]PASS[/green] ({result.validation_score:.0%})"
        if result.passes_validation
        else f"[yellow]NEEDS REVIEW[/yellow] ({result.validation_score:.0%})"
    )
    console.print(table)

    if result.issues:
        errors = [i for i in result.issues if i.get("severity") == "error"]
        if errors:
            console.print(f"\n[bold red]{len(errors)} error(s) flagged — run "
                          f"`mcg correct` to review.[/bold red]")


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("question")
@click.option("--project", "-p", default=None,
              help="Scope the query to a specific project.")
@click.pass_context
def query(ctx: click.Context, question: str, project: str | None) -> None:
    """Ask QUESTION — answered using both the KG and context graph."""
    from mcg.agents.orchestrator import Orchestrator

    db_path = ctx.obj["db"]
    orch = Orchestrator(db_path=db_path)

    with console.status("[bold green]Querying…"):
        answer = orch.query(question, project_name=project)

    console.print(Panel(answer, title="[cyan]Answer[/cyan]", expand=False))


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------

@cli.command()
@click.pass_context
def stats(ctx: click.Context) -> None:
    """Show memory and knowledge graph statistics."""
    from mcg.agents.orchestrator import Orchestrator

    db_path = ctx.obj["db"]
    orch = Orchestrator(db_path=db_path)
    s = orch.stats

    table = Table(title="Context Graph Statistics", show_header=True)
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    labels = {
        "active_projects":       "Active Projects",
        "documents_processed":   "Documents Processed",
        "kg_entities":           "KG Entities",
        "kg_relationships":      "KG Relationships",
        "total_decisions":       "Total Decisions",
        "successful_decisions":  "Successful Decisions",
        "user_overrides":        "User Overrides (corrections)",
        "upvoted_decisions":     "Upvoted Decisions",
        "active_patterns":       "Active Patterns",
        "tribal_knowledge_items":"Tribal Knowledge Items",
        "total_corrections":     "Total Corrections",
        "pending_tk_candidates": "[yellow]Pending TK Candidates[/yellow]",
    }
    for key, label in labels.items():
        val = s.get(key, 0)
        table.add_row(label, str(val))

    console.print(table)

    if s.get("pending_tk_candidates", 0) > 0:
        console.print(
            f"\n[yellow]Tip:[/yellow] {s['pending_tk_candidates']} TK candidate(s) "
            f"awaiting review. Run [bold]mcg review[/bold]."
        )


# ---------------------------------------------------------------------------
# correct
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--decision-id", "-d", default=None,
              help="Decision ID to correct (omit to browse recent decisions).")
@click.option("--project", "-p", default=None,
              help="Limit browsing to a specific project.")
@click.pass_context
def correct(ctx: click.Context, decision_id: str | None, project: str | None) -> None:
    """Correct a past decision.  Creates a TK candidate from the delta."""
    from mcg.agents.orchestrator import Orchestrator
    from mcg.models.context import Correction

    db_path = ctx.obj["db"]
    orch = Orchestrator(db_path=db_path)
    cg = orch.context_graph

    if not decision_id:
        # Show recent decisions to choose from
        if project:
            projects = cg.list_projects()
            proj = next((p for p in projects if p["name"] == project), None)
            project_id = proj["id"] if proj else None
        else:
            project_id = None

        recent = cg.get_recent_decisions_for_project(project_id or "", 20) if project_id else []
        if not recent:
            # Fall back to latest decisions across all projects
            rows = orch._db.fetchall(
                "SELECT * FROM decisions ORDER BY created_at DESC LIMIT 20"
            )
            recent = [dict(r) for r in rows]

        if not recent:
            console.print("[yellow]No decisions found.[/yellow]")
            return

        table = Table(title="Recent Decisions", show_header=True)
        table.add_column("#", style="dim")
        table.add_column("ID", style="cyan", no_wrap=True)
        table.add_column("Type")
        table.add_column("Choice (preview)")
        table.add_column("Outcome")
        table.add_column("Driver")
        for i, d in enumerate(recent):
            table.add_row(
                str(i + 1),
                d["id"][:8] + "…",
                d["decision_type"],
                str(d["choice"])[:50],
                d.get("outcome", "unknown"),
                d.get("convergence_driver", "auto"),
            )
        console.print(table)

        idx_str = Prompt.ask("Select decision # to correct (or 'q' to quit)")
        if idx_str.lower() == "q":
            return
        try:
            decision_id = recent[int(idx_str) - 1]["id"]
        except (ValueError, IndexError):
            console.print("[red]Invalid selection.[/red]")
            return

    decision = cg.get_decision(decision_id)
    if not decision:
        console.print(f"[red]Decision {decision_id} not found.[/red]")
        return

    console.print(Panel(
        f"[bold]Type:[/bold] {decision['decision_type']}\n"
        f"[bold]Current choice:[/bold]\n{str(decision['choice'])[:500]}\n"
        f"[bold]Rationale:[/bold] {decision.get('rationale', 'n/a')}",
        title=f"[cyan]Decision {decision_id[:8]}…[/cyan]",
    ))

    corrected_choice = Prompt.ask("Enter corrected choice")
    rationale = Prompt.ask("Rationale for correction (optional)", default="")
    corrected_by = Prompt.ask("Your name / identifier", default="user")

    correction = Correction(
        decision_id=decision_id,
        corrected_by=corrected_by,
        original_choice=decision["choice"],
        corrected_choice=corrected_choice,
        correction_rationale=rationale,
    )
    cg.save_correction(correction)
    console.print(
        f"\n[green]Correction saved.[/green]  "
        f"A TK candidate has been created from the delta. "
        f"Run [bold]mcg review[/bold] to approve it."
    )


# ---------------------------------------------------------------------------
# upvote
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("decision_id")
@click.pass_context
def upvote(ctx: click.Context, decision_id: str) -> None:
    """Mark DECISION_ID as correct (+1 quality signal)."""
    from mcg.agents.orchestrator import Orchestrator

    db_path = ctx.obj["db"]
    orch = Orchestrator(db_path=db_path)
    new_total = orch.context_graph.upvote_decision(decision_id)
    console.print(
        f"[green]Upvoted[/green] decision [cyan]{decision_id[:8]}…[/cyan]  "
        f"Total upvotes: [bold]{new_total}[/bold]"
    )


# ---------------------------------------------------------------------------
# review  (TK candidates from correction deltas)
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--domain", "-d", default=None,
              help="Filter candidates by domain.")
@click.pass_context
def review(ctx: click.Context, domain: str | None) -> None:
    """Review pending tribal-knowledge candidates derived from correction deltas."""
    from mcg.agents.orchestrator import Orchestrator

    db_path = ctx.obj["db"]
    orch = Orchestrator(db_path=db_path)
    cg = orch.context_graph
    candidates = cg.get_pending_tk_candidates(domain=domain)

    if not candidates:
        console.print("[green]No pending TK candidates. You're all caught up![/green]")
        return

    console.print(f"\n[bold]{len(candidates)} TK candidate(s) await review.[/bold]\n")
    reviewer = Prompt.ask("Your reviewer name", default="user")

    for c in candidates:
        console.print(Panel(
            f"[bold]Category:[/bold] {c['category']}\n"
            f"[bold]Text:[/bold] {c['text']}",
            title=f"[cyan]Candidate {c['id'][:8]}…[/cyan]",
        ))
        verdict = Prompt.ask(
            "Approve as tribal knowledge?",
            choices=["y", "n", "q"],
            default="y",
        )
        if verdict == "q":
            console.print("[dim]Review paused.[/dim]")
            break
        if verdict == "y":
            promoted_domain = Prompt.ask("Domain for this rule", default=domain or "general")
            tk = cg.approve_tk_candidate(c["id"], reviewed_by=reviewer, domain=promoted_domain)
            if tk:
                console.print(f"  [green]Approved → TribalKnowledge {tk.id[:8]}…[/green]")
        else:
            cg.reject_tk_candidate(c["id"], reviewed_by=reviewer)
            console.print("  [dim]Rejected.[/dim]")

    console.print("\n[bold green]Review complete.[/bold green]")


if __name__ == "__main__":
    cli()
