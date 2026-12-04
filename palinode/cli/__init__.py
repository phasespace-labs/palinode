import logging
import click
from palinode import __version__
from palinode.core.brand import BANNER
from palinode.core.config import config

_cli_logger = logging.getLogger("palinode.config")
from palinode.cli.aliases import aliases
from palinode.cli.handoff import handoff
from palinode.cli.project import project
from palinode.cli.prime import prime
from palinode.cli.search import search
from palinode.cli.save import save
from palinode.cli.status import status
from palinode.cli.diff import diff
from palinode.cli.consolidate import consolidate
from palinode.cli.archive import archive
from palinode.cli.archive_expired import archive_expired
from palinode.cli.restore import restore, unretract, forget_withdraw
from palinode.cli.trigger import trigger
from palinode.cli.doctor import doctor
from palinode.cli.manage import reindex, rebuild_fts, split_layers, bootstrap_ids
from palinode.cli.git import blame, history, rollback, push
from palinode.cli.trace import trace
from palinode.cli.explain import explain
from palinode.cli.query import entities
from palinode.cli.session_end import session_end
from palinode.cli.read import read
from palinode.cli.list_cmd import list_cmd
from palinode.cli.lint import lint
from palinode.cli.resolve import resolve
from palinode.cli.review import review
from palinode.cli.corrections import corrections
from palinode.cli.ingest import ingest
from palinode.cli.prompt import prompt
from palinode.cli.migrate import migrate
from palinode.cli.init import init
from palinode.cli.hooks import hooks
from palinode.cli.mcp_config import mcp_config
from palinode.cli.embedding_tools import dedup_suggest, orphan_repair, cluster_neighbors, topic_coverage
from palinode.cli.obsidian_sync import obsidian_sync
from palinode.cli.retrieval_stats import retrieval_stats
from palinode.cli.import_vault import import_cmd
from palinode.cli.depends import depends
from palinode.cli.mcp_smoke import mcp_smoke
from palinode.cli.worktree import worktree_reconcile
from palinode.cli.repair_status import repair_status
from palinode.cli.controls import controls

def _print_version(ctx: click.Context, param: click.Parameter, value: bool) -> None:
    if not value or ctx.resilient_parsing:
        return
    click.echo(f"{BANNER}\n\npalinode {__version__}")
    ctx.exit()


@click.group()
@click.option(
    "--version",
    is_flag=True,
    callback=_print_version,
    expose_value=False,
    is_eager=True,
    help="Show the version banner and exit.",
)
def main():
    """Palinode — persistent agent memory.

    PALINODE_DIR names the memory directory and the palinode.config.yaml read
    from it. Unset, it is ~/palinode. With no config file found, Palinode runs
    on built-in defaults and says so.
    """
    _cli_logger.info(
        "palinode.config: memory_dir=%s db_path=%s",
        config.memory_dir,
        config.db_path,
    )
    for warning in config.validate_paths():
        _cli_logger.warning(warning)


@main.command()
def banner() -> None:
    """Print the Palinode ASCII brand mark."""
    click.echo(BANNER)

# Registration
main.add_command(prime)
main.add_command(search)
main.add_command(save)
main.add_command(status)
main.add_command(diff)
main.add_command(consolidate)
main.add_command(consolidate, name="dream")
main.add_command(archive)
main.add_command(archive_expired)
main.add_command(restore)
main.add_command(unretract)
main.add_command(forget_withdraw)
main.add_command(trigger)
main.add_command(doctor)

# Manage
main.add_command(reindex)
main.add_command(rebuild_fts)
main.add_command(split_layers)
main.add_command(bootstrap_ids)

# Git
main.add_command(blame)
main.add_command(history)
main.add_command(trace)
main.add_command(explain)
main.add_command(rollback)
main.add_command(push)

# Query
main.add_command(entities)
main.add_command(read)
main.add_command(list_cmd, name="list")
main.add_command(lint)
main.add_command(aliases)
main.add_command(handoff)
main.add_command(project)
main.add_command(resolve)
main.add_command(review)
main.add_command(corrections)
main.add_command(ingest)
main.add_command(migrate)

# Prompts
main.add_command(prompt)

# Session
main.add_command(session_end)

# Project scaffolding
main.add_command(init)
main.add_command(hooks)

# Diagnostics
main.add_command(mcp_config, name="mcp-config")

# Maintenance
main.add_command(worktree_reconcile, name="worktree-reconcile")
main.add_command(repair_status, name="repair-status")
main.add_command(controls)

# Embedding tools (Obsidian wiki maintenance helpers)
main.add_command(dedup_suggest)
main.add_command(orphan_repair)
main.add_command(cluster_neighbors)
main.add_command(topic_coverage)

# Obsidian integration — backfill / migration (Deliverable E)
main.add_command(obsidian_sync, name="obsidian-sync")

# Instrumentation (— ADR-007 prerequisite)
main.add_command(retrieval_stats, name="retrieval-stats")

# Vault import
main.add_command(import_cmd, name="import")

# Dependency graph
main.add_command(depends)

# Harness smoke checklist (parent)
main.add_command(mcp_smoke, name="mcp-smoke")

@main.command()
@click.option("--watcher/--no-watcher", default=True, help="Run memory watcher")
@click.option("--api/--no-api", default=True, help="Run API server")
def start(watcher, api):
    """Start Palinode services in the foreground."""
    from multiprocessing import Process
    from rich.console import Console
    from palinode.api.server import main as api_main
    from palinode.indexer.watcher import main as watcher_main
    
    console = Console()
    processes = []

    if api:
        console.print("[green]Starting API server...[/green]")
        processes.append(Process(target=api_main, daemon=False))

    if watcher:
        console.print("[green]Starting watcher...[/green]")
        processes.append(Process(target=watcher_main, daemon=False))

    if not processes:
        console.print("[yellow]No services specified to start.[/yellow]")
        return

    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join()
    except KeyboardInterrupt:
        console.print("\n[yellow]Stopping services...[/yellow]")
        for process in processes:
            if process.is_alive():
                process.terminate()
        for process in processes:
            process.join(timeout=5)

@main.command()
@click.option("--watcher/--no-watcher", default=True, help="Stop memory watcher")
@click.option("--api/--no-api", default=True, help="Stop API server")
def stop(watcher, api):
    """Stop Palinode services (Linux/systemd only)."""
    import subprocess
    import shutil
    from rich.console import Console

    from palinode.core.systemd_units import (
        WATCHER_UNIT_NAMES,
        resolve_active_watcher_unit,
    )

    console = Console()
    
    if not shutil.which("systemctl"):
        console.print("[red]Error: 'systemctl' not found. This command requires systemd (Linux).[/red]")
        raise SystemExit(1)
        
    # (unit, is_user_unit). The watcher unit is resolved, not assumed: a host
    # installed via WATCHER_UNIT_NAME runs it as e.g. palinode-indexer.service,
    # and stopping the hardcoded name there left the watcher running.
    services: list[tuple[str, bool]] = []
    if api:
        services.append(("palinode-api.service", False))
    if watcher:
        services.append(resolve_active_watcher_unit() or (WATCHER_UNIT_NAMES[0], False))

    if not services:
        return

    failed = False
    for svc, user_unit in services:
        manager = "user" if user_unit else "system"
        console.print(f"[yellow]Stopping {svc} ({manager} manager)...[/yellow]")
        cmd = (
            ["systemctl", "--user", "stop", svc]
            if user_unit
            else ["sudo", "systemctl", "stop", svc]
        )
        try:
            subprocess.run(cmd, check=True)
            console.print(f"[green]✓ {svc} stopped.[/green]")
        except subprocess.CalledProcessError as e:
            failed = True
            console.print(f"[red]✗ Failed to stop {svc}: {e}[/red]")

    if failed:
        raise SystemExit(1)

@main.group()
def config_cmd():
    """Manage Palinode configuration."""
    pass

@config_cmd.command(name="view")
@click.option("--format", "fmt", type=click.Choice(["json", "yaml"]), default="yaml", help="Output format")
def config_view(fmt):
    """View current configuration."""
    from palinode.core.config import config
    from palinode.cli._format import console
    import yaml
    import json
    from rich.syntax import Syntax
    
    if fmt == "json":
        # Pydantic core conversion
        content = json.dumps(config.__dict__, indent=2, default=str)
        syntax = Syntax(content, "json", theme="monokai")
    else:
        # Pydantic to dict then yaml
        # We need to handle the nested dataclasses. `list` resolved by-name
        # was historically shadowed by the palinode.cli.list submodule
        # we now reference the builtin directly through `builtins`
        # as a belt-and-suspenders guard against any future name collision.
        import builtins
        def to_dict(obj):
            if hasattr(obj, "__dict__"):
                return {k: to_dict(v) for k, v in obj.__dict__.items() if not k.startswith("_")}
            try:
                if isinstance(obj, builtins.list):
                    return [to_dict(x) for x in obj]
            except TypeError:
                # Defensive: a field that isn't a serialisable type still
                # renders as repr() rather than crashing the whole view.
                return repr(obj)
            return obj
        content = yaml.dump(to_dict(config), sort_keys=False)
        syntax = Syntax(content, "yaml", theme="monokai")
    
    console.print(syntax)

@config_cmd.command(name="edit")
def config_edit():
    """Open configuration file in default editor."""
    import os
    import subprocess

    from palinode.cli._format import console

    config_file = os.environ.get("PALINODE_CONFIG", "palinode.config.yaml")
    if not os.path.exists(config_file):
        # Check standard locations
        from palinode.core.config import config
        config_file = os.path.join(config.memory_dir, "palinode.config.yaml")
        if not os.path.exists(config_file):
             console.print("[red]Error: Config file not found at default locations.[/red]")
             raise SystemExit(1)

    editor = os.environ.get("EDITOR", "vi")
    try:
        subprocess.run([editor, config_file], check=True)
    except Exception as e:
        console.print(f"[red]Error opening editor: {e}[/red]")
        raise SystemExit(1)

main.add_command(config_cmd, name="config")

if __name__ == "__main__":
    main()
