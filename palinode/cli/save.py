import json as _json

import click
from palinode.cli._api import HTTPStatusError, api_client
from palinode.cli._format import console, print_result, get_default_format, OutputFormat
from palinode.core.lifecycle_render import render_retained_copies
from palinode.core.operations import MEMORY_TYPES

#: Statuses whose ``detail`` is a save refusal worth showing (path, type, validation).
_REFUSAL_STATUSES = frozenset({400, 422})


def _refusal_detail(body: object) -> str | None:
    """The API's own refusal text from a parsed body, or None.

    A ``detail`` string, or a validation list whose items are strings or carry a
    string ``msg``. Nothing else, and never the raw body: a proxy page or a body
    with other fields must not reach the terminal.
    """
    if not isinstance(body, dict):
        return None
    detail = body.get("detail")
    if isinstance(detail, str):
        return detail.strip() or None
    if isinstance(detail, list):
        parts = [
            item if isinstance(item, str) else item.get("msg")
            for item in detail
            if isinstance(item, str) or (isinstance(item, dict) and isinstance(item.get("msg"), str))
        ]
        text = "; ".join(part.strip() for part in parts if part and part.strip())
        return text or None
    return None


@click.command()
@click.argument("content", required=False)
@click.option(
    "--type",
    "memory_type",
    type=click.Choice(MEMORY_TYPES),
    required=False,
    help="Memory type (e.g. PersonMemory, Decision, Insight, ProjectSnapshot)",
)
@click.option("--ps", "is_ps", is_flag=True, help="Shorthand for --type ProjectSnapshot (Palinode Save a mid-session snapshot)")
@click.option("--entity", "entities", multiple=True, help="Entity tag (e.g. person/X, project/X)")
@click.option(
    "-p",
    "--project",
    help="Project slug shorthand — e.g. 'palinode' becomes entity 'project/palinode'. "
         "Pairs with `palinode session-end -p` for consistent project tagging.",
)
@click.option("--file", "file_path", type=click.Path(exists=True), help="Read content from file instead of argument")
@click.option("--title", help="Optional title override")
@click.option(
    "--slug",
    help="URL-safe filename slug.  Auto-generated from content if omitted.",
)
@click.option(
    "--path",
    "path",
    help="File to write, relative to the memory dir and ending in .md "
    "(e.g. team/designer/role.md), in place of <category>/<slug>.md. Not with --slug.",
)
@click.option(
    "--set-type",
    "set_type",
    is_flag=True,
    default=False,
    help="With --path: write --type into an existing file that has no type (a legacy "
    "file). Without it, a path save refuses an untyped file. A typed file keeps its type.",
)
@click.option(
    "--core/--no-core",
    "core",
    default=None,
    help=(
        "Mark this memory as core (always injected at session start).  "
        "Only for who the user is and how to work with them, an active project "
        "(gist + pointer), or a standing rule that changes agent behaviour.  "
        "Refused over context.core_gist_max_chars, on dated snapshots, daily and "
        "session-end notes, and test or probe sources; an expires_at is stamped "
        "when none is given.  Defaults to unset (regular memory)."
    ),
)
@click.option(
    "--confidence",
    type=float,
    help=(
        "Confidence in this memory's accuracy (0.0–1.0).  Stored as "
        "frontmatter; consumed by consolidation."
    ),
)
@click.option(
    "--importance",
    "priority",
    type=click.IntRange(1, 5),
    help="Human-assigned memory priority (1–5). Stored as `priority` frontmatter.",
)
@click.option("--important", is_flag=True, help="Shortcut for --importance 4.")
@click.option("--critical", is_flag=True, help="Shortcut for --importance 5.")
@click.option(
    "--metadata-json",
    "metadata",
    help=(
        "Extra frontmatter fields as a JSON object string, "
        "e.g. --metadata-json '{\"topic\": \"deployment\"}'.  "
        "Parsed before sending — matches the API's `metadata` field."
    ),
)
@click.option(
    "--external-ref",
    "external_ref_pairs",
    multiple=True,
    metavar="KEY=VALUE",
    help=(
        "SDLC object reference in KEY=VALUE form. Repeatable. "
        "e.g. --external-ref gitlab_mr=myorg/myrepo!42 "
        "--external-ref linear_issue=PAL-1"
    ),
)
@click.option("--source", help="Source surface (e.g., claude-code, cursor, api)")
@click.option(
    "--cite",
    "sources",
    multiple=True,
    metavar="REF::QUOTE",
    help=(
        "Source-citation anchor in REF::QUOTE form (split on the first '::'). "
        "Repeatable. REF is a path under the memory dir; QUOTE is the exact "
        "cited passage. The integrity hash is computed on save. "
        "e.g. --cite 'research/paper.md::the exact cited passage'"
    ),
)
@click.option(
    "--claim",
    "claims",
    multiple=True,
    metavar="TEXT::REF::QUOTE",
    help=(
        "Claim-level source anchor in TEXT::REF::QUOTE form (split on the "
        "first two '::'). TEXT is the claim as stated in the memory, REF is "
        "the cited source path under the memory dir, and QUOTE is the exact "
        "passage that justifies the claim. The stable claim_id and integrity "
        "hash are computed on save; read back with `palinode blame --claims`. "
        "Repeatable. e.g. --claim 'embed moved to the GPU host::decisions/embed-move.md::the exact passage'"
    ),
)
@click.option(
    "--contradicts",
    "contradicts",
    multiple=True,
    metavar="REF",
    help=(
        "Typed conflict link: a memory ref (category/slug) this memory "
        "conflicts with. Repeatable. Records the conflict WITHOUT picking a "
        "winner — surfaced by `palinode lint`. e.g. --contradicts decisions/old-choice"
    ),
)
@click.option(
    "--backed-by",
    "backed_by",
    multiple=True,
    metavar="REF",
    help=(
        "Typed evidence link: a source/fact ref (category/slug) that "
        "supports this memory. Repeatable. e.g. --backed-by research/paper"
    ),
)
@click.option(
    "--update-policy",
    "update_policy",
    type=click.Choice(["append", "replace"]),
    default=None,
    help=(
        "How a save to an EXISTING slug is written (ADR-015). 'append' adds to "
        "the document: the existing body is kept and this content lands under a "
        "dated heading beneath it. 'replace' overwrites the body, keeps record "
        "frontmatter except old-body metadata, and marks a "
        "living/current-state document consolidation never supersedes/archives. "
        "Omit and the save replaces the body with the same frontmatter rule "
        "without marking anything. Persisted as "
        "sticky frontmatter, so the file remembers its regime."
    ),
)
@click.option(
    "--epistemic",
    "epistemic",
    type=click.Choice(["fact", "inference", "open_question", "unverified"]),
    default=None,
    help=(
        "Epistemic marker (ADR-018): the KIND of claim this memory makes — "
        "'fact' (observed/verified), 'inference' (derived, lower trust), "
        "'open_question' (unresolved), or 'unverified' (asserted but not "
        "checked). Omit to leave the memory unmarked (no claim — not treated "
        "as fact); persisted as frontmatter only when set."
    ),
)
@click.option(
    "--sync/--no-sync",
    default=False,
    help="Run the write-time contradiction check inline and include its result "
         "in the response. Default is async (fire-and-forget). Requires "
         "consolidation.write_time.enabled in config.",
)
@click.option("--format", "fmt", type=click.Choice(["json", "text"]), help="Output format")
def save(
    content,
    memory_type,
    is_ps,
    entities,
    project,
    file_path,
    title,
    slug,
    path,
    set_type,
    core,
    confidence,
    priority,
    important,
    critical,
    metadata,
    external_ref_pairs,
    source,
    sources,
    claims,
    contradicts,
    backed_by,
    update_policy,
    epistemic,
    sync,
    fmt,
):
    """Store a new memory.

    Use --ps as shorthand for --type ProjectSnapshot when dropping a quick
    mid-session note ("Palinode Save"). For structured session wrap-ups with
    decisions and blockers, use `palinode session-end` instead.
    """
    if file_path:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

    if not content:
        console.print("[red]Error: Must provide content or a file.[/red]")
        raise click.Abort()

    # Resolve memory type: --ps is shorthand for ProjectSnapshot
    if is_ps and memory_type and memory_type != "ProjectSnapshot":
        console.print(f"[red]Error: --ps conflicts with --type {memory_type}. Pick one.[/red]")
        raise click.Abort()
    if is_ps:
        memory_type = "ProjectSnapshot"
    if not memory_type:
        console.print("[red]Error: Must provide --type or --ps.[/red]")
        raise click.Abort()

    priority_flags = int(priority is not None) + int(important) + int(critical)
    if priority_flags > 1:
        console.print("[red]Error: --importance, --important, and --critical conflict. Pick one.[/red]")
        raise click.Abort()
    if important:
        priority = 4
    elif critical:
        priority = 5

    # Parse --metadata-json into a dict.  Reject non-object payloads to
    # keep the API contract clear (metadata merges into a dict frontmatter).
    if metadata:
        raw = metadata
        try:
            metadata = _json.loads(raw)
        except _json.JSONDecodeError as e:
            console.print(f"[red]Error: --metadata-json is not valid JSON: {e}[/red]")
            raise click.Abort()
        if not isinstance(metadata, dict):
            console.print("[red]Error: --metadata-json must be a JSON object.[/red]")
            raise click.Abort()
    else:
        metadata = None

    # Parse --external-ref KEY=VALUE pairs into a dict.
    external_refs: dict | None = None
    if external_ref_pairs:
        external_refs = {}
        for pair in external_ref_pairs:
            if "=" not in pair:
                console.print(
                    f"[red]Error: --external-ref must be KEY=VALUE, got: {pair!r}[/red]"
                )
                raise click.Abort()
            key, _, value = pair.partition("=")
            external_refs[key.strip()] = value

    # Parse --cite REF::QUOTE pairs into source-citation anchors.
    # Split on the FIRST '::' so quotes may themselves contain '::'.
    source_anchors: list[dict] | None = None
    if sources:
        source_anchors = []
        for raw in sources:
            if "::" not in raw:
                console.print(
                    f"[red]Error: --cite must be REF::QUOTE, got: {raw!r}[/red]"
                )
                raise click.Abort()
            ref, _, quote = raw.partition("::")
            source_anchors.append({"ref": ref.strip(), "quote": quote})

    # Parse --claim TEXT::REF::QUOTE triples into claim-level anchors.
    # Split on the FIRST TWO '::' so the quote may itself contain '::'.
    claim_anchors: list[dict] | None = None
    if claims:
        claim_anchors = []
        for raw in claims:
            parts = raw.split("::", 2)
            if len(parts) != 3:
                console.print(
                    f"[red]Error: --claim must be TEXT::REF::QUOTE, got: {raw!r}[/red]"
                )
                raise click.Abort()
            text, ref, quote = parts
            claim_anchors.append(
                {"text": text.strip(), "source_id": ref.strip(), "span": {"quote": quote}}
            )

    try:
        # ADR-010: do not default source here. The HTTP client sets
        # X-Palinode-Source: cli on every request; only forward `source` in
        # the body when the user explicitly passed --source.
        result = api_client.save(
            content,
            memory_type,
            # Nothing when no --entity was given: the save spec sends a list only when set.
            entities=list(entities) or None,
            title=title,
            source=source,
            sync=sync,
            project=project,
            slug=slug,
            path=path,
            set_type=set_type,
            core=core,
            confidence=confidence,
            priority=priority,
            metadata=metadata,
            external_refs=external_refs,
            update_policy=update_policy,
            sources=source_anchors,
            claims=claim_anchors,
            epistemic=epistemic,
            contradicts=list(contradicts) or None,
            backed_by=list(backed_by) or None,
        )

        output_fmt = OutputFormat(fmt) if fmt else get_default_format()

        if output_fmt == OutputFormat.JSON:
            print_result(result, fmt=output_fmt)
        else:
            # Prefer the server-computed relative path (ADR-010 parity
            # with MCP/API) so the console message never leaks an absolute
            # filesystem path.
            filename = result.get("rel_path") or result.get("file_path", result.get("file", "unknown"))
            id_str = result.get("id", "unknown")
            save_outcome = result.get("save_outcome")
            if save_outcome == "disambiguated":
                original_slug = result.get("disambiguated_from")
                outcome_text = (
                    f"disambiguated from {original_slug}"
                    if original_slug
                    else "disambiguated"
                )
            elif save_outcome in {"created", "resaved", "replaced"}:
                outcome_text = save_outcome
            else:
                # Graceful compatibility with an older API server.
                outcome_text = None
            if save_outcome == "appended":
                # Say the verb, not a parenthetical status — an append is a
                # different act from an overwrite and the receipt must not read
                # the same as one (mirrors the MCP confirmation line).
                label = "Appended"
            elif outcome_text:
                label = f"Saved ({outcome_text})"
            else:
                label = "Saved"
            console.print(f"[green]{label}:[/green] {filename} (id: {id_str})")
            if result.get("core_expires_at_stamped"):
                # Core admission: the server gave this core memory an expiry.
                console.print(
                    f"[dim]  core: expires_at stamped {result['core_expires_at_stamped']}; "
                    "set metadata.expires_at to choose another[/dim]"
                )
            # The file is persisted (and git-committed) regardless of embedding.
            # If the inline embed didn't complete — cold/absent Ollama — say so
            # plainly instead of leaving the user thinking the save half-failed:
            # the memory is safe and keyword-searchable now; the watcher re-embeds
            # for semantic recall once the embedder is back.
            if result.get("retrieval_mode") == "lexical":
                state = "ready" if result.get("indexed") else "not indexed"
                console.print(f"[dim]  lexical retrieval: {state}[/dim]")
            elif "embedded" in result and not result.get("embedded"):
                console.print(
                    "[yellow]  embedding deferred[/yellow] — saved and keyword-searchable now; "
                    "semantic recall follows once the embedder is reachable "
                    "(run `palinode doctor` if this persists)."
                )
            # A forget request retired memories; the ones quoting or citing
            # them were not reached and stay in recall.
            for line in render_retained_copies(
                (result.get("forget") or {}).get("retained_copies")
            ):
                click.echo(line)
            if sync and "write_time_check" in result:
                check = result["write_time_check"]
                ops = check.get("operations", [])
                applied = check.get("applied_stats", {})
                ms = check.get("llm_latency_ms", 0)
                console.print(
                    f"[dim]Write-time check:[/dim] {len(ops)} ops proposed, "
                    f"applied={applied}, llm={ms}ms"
                )

    except HTTPStatusError as e:
        try:
            detail = e.response.json()
        except ValueError:
            detail = None
        if (
            e.response.status_code == 403
            and isinstance(detail, dict)
            and detail.get("detail") == "capture_paused"
        ):
            console.print(
                "[red]Error saving memory: capture_paused — capture is paused.[/red]"
            )
            console.print(
                "Check `palinode controls status`. To enable capture, run:\n"
                "`palinode controls resume --capture --no-recall`."
            )
        else:
            message = f"Error saving memory: API returned {e.response.status_code}."
            # A save refusal (400/422) names its reason, and `--path` has many.
            # Only the API's own string or validation detail is shown: never a
            # raw body (a proxy page) and never another status's detail.
            reason = _refusal_detail(detail) if e.response.status_code in _REFUSAL_STATUSES else None
            if reason:
                message = f"Error saving memory: API returned {e.response.status_code}: {reason}"
            # Plain echo, so a `[...]` in a path is not read as rich markup.
            click.echo(message)
        raise click.Abort() from e
    except Exception as e:
        console.print(f"[red]Error saving memory: {str(e)}[/red]")
        raise click.Abort()
