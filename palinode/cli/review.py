
import click
from rich.console import Console
from rich.markup import escape

from palinode.cli._api import HTTPStatusError, RequestError, api_client
from palinode.cli._format import OutputFormat, emit_json, get_default_format

console = Console()


@click.command()
@click.argument("project", required=False)
@click.option(
    "--core", is_flag=True, default=False,
    help="Review the core: true memories instead: one proposed op per memory.",
)
@click.option("--format", "fmt", type=click.Choice(["json", "text"]), help="Output format")
def review(project, core, fmt):
    """Advisory project-memory review.

    Composes the deterministic health signals scoped to PROJECT (a slug like
    'palinode' or a typed ref 'project/palinode') and proposes corrective ops —
    read-only, applies nothing. Omit PROJECT to review the whole store.

    With --core, reviews every core: true memory wherever it lives and proposes
    one op per memory (KEEP, DEMOTE, SET_EXPIRY, TRIM_TO_GIST or SUPERSEDE).
    """
    try:
        data = api_client.review(project, core=core)
    except HTTPStatusError as e:
        console.print(f"[red]Error: API returned {e.response.status_code}[/red]")
        raise SystemExit(1)
    except RequestError:
        # Fallback to local in-process review if the API is down.
        from palinode.core.review import run_review
        data = run_review(project=project, core=core)

    output_fmt = OutputFormat(fmt) if fmt else get_default_format()
    if output_fmt == OutputFormat.JSON:
        emit_json(data)
        return

    scope = data.get("project") or "whole store"
    summary = data.get("summary", {})
    if data.get("core"):
        _render_core(data, scope, summary)
        return
    console.print(f"\n[bold green]Palinode Memory Review[/bold green] — {scope}\n")
    console.print(
        f"[dim]{summary.get('scope_file_count', 0)} memories in scope · "
        f"{summary.get('finding_count', 0)} findings · "
        f"{summary.get('proposed_op_count', 0)} proposed ops[/dim]\n"
    )

    findings = data.get("findings", {})
    _section(findings.get("stale", []), "Stale active files", lambda x: f"{x['file']} ({x['days_old']} days)")
    _section(findings.get("open_questions", []), "Long-unresolved open questions", lambda x: f"{x['file']} ({x['days_old']} days)")
    _section(findings.get("contradictions", []), "Open contradictions", lambda x: f"{x['file']} → {', '.join(x.get('contradicts', []))}")
    _section(findings.get("orphaned", []), "Orphaned memories", lambda x: x)
    _section(findings.get("missing_descriptions", []), "Missing descriptions", lambda x: x)
    _section(findings.get("wiki_drift", []), "Wiki drift", lambda x: x["file"])

    ops = data.get("proposed_ops", [])
    if ops:
        console.print(f"[bold cyan]Proposed ops ({len(ops)})[/bold cyan] [dim](advisory — none applied)[/dim]")
        for op in ops:
            console.print(f"  [cyan]{op['op']}[/cyan] {op.get('file', '')}\n    [dim]{op.get('reason', '')}[/dim]")
    else:
        console.print("[green]✓ No corrective ops proposed[/green]")

    for hint in data.get("hints", []):
        console.print(f"[dim]· {hint}[/dim]")


def _render_core(data, scope, summary):
    console.print(f"\n[bold green]Palinode Core Review[/bold green] — {scope}\n")
    console.print(
        f"[dim]{summary.get('scope_file_count', 0)} core memories · "
        f"{summary.get('proposed_op_count', 0)} with a proposed action "
        f"(advisory — none applied)[/dim]\n"
    )
    if not data.get("access_recorded", True):
        console.print(f"[dim]Last access not available: {data.get('access_error')}[/dim]\n")
    for item in data.get("unreadable", []):
        console.print(f"[red]Unreadable:[/red] {escape(item['file'])} — {escape(item['error'])}")
    for op in data.get("proposed_ops", []):
        color = "green" if op["op"] == "KEEP" else "cyan"
        console.print(
            f"  [{color}]{op['op']}[/{color}] {escape(op.get('file', ''))}\n"
            f"    [dim]{escape(op.get('reason', ''))}[/dim]",
            highlight=False,
        )
    # Status changes for project records, from the derived active-projects index.
    project_ops = data.get("project_proposals", [])
    if project_ops:
        console.print(f"\n[bold cyan]Project status ({len(project_ops)})[/bold cyan]")
    for op in project_ops:
        console.print(
            f"  [cyan]{op['op']}[/cyan] {escape(op.get('file', ''))} "
            f"({escape(op.get('project', ''))})\n"
            f"    [dim]{escape(op.get('reason', ''))}[/dim]",
            highlight=False,
        )
    from palinode.core.active_projects import diff_lines

    diff = (data.get("projects") or {}).get("index_diff")
    differences = diff_lines(diff) if diff else []
    if differences:
        index = escape(data["projects"]["hand_index"])
        console.print(f"\n[bold cyan]Project index[/bold cyan] [dim]{index} is hand-written and wins[/dim]")
        for line in differences:
            console.print(f"  {escape(line)}", highlight=False)


def _section(items, title, render):
    if not items:
        return
    console.print(f"[bold yellow]{title} ({len(items)})[/bold yellow]")
    for it in items:
        try:
            console.print(f"  - {render(it)}")
        except Exception:
            console.print(f"  - {it}")
    console.print("")
