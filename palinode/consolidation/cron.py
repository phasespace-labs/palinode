"""
Palinode Consolidation Cron Entry Point

Three-tier memory freshness:
  Tier 1: Session append (hook/MCP, every session, free — captures intent + result)
  Tier 2: Nightly dedup (--nightly, UPDATE/SUPERSEDE only, per-project watermark)
  Tier 3: Weekly deep clean (full ops, 3-day lookback)

Crontab examples (times in UTC; nightly at 4am PT during PDT):
    # Nightly — lightweight dedup of everything not yet consolidated
    0 11 * * * cd /path/to/palinode && PALINODE_DIR=~/.palinode venv/bin/python -m palinode.consolidation.cron --nightly

    # Weekly — full compaction with MERGE/ARCHIVE
    0 12 * * 0 cd /path/to/palinode && PALINODE_DIR=~/.palinode venv/bin/python -m palinode.consolidation.cron --days 3

``--days N`` means two different things, one per pass, and the nightly's changed:

* **Weekly** — the lookback window, as it always was.
* **Nightly** — the *catch-up bound*. The nightly selects notes newer than each
  project's watermark, so a window no longer decides what it reads; ``--days N``
  now bounds how far back a cold or long-failed mark may reach. Existing cron
  lines keep working and cover at least what they used to: a line that widened
  the window to self-heal skipped nights is now buying catch-up headroom
  instead, and the pass says so in its log. The flag is not removed.

The schedule above is now an upper bound, not the trigger: this entry point
consults the activity gate (``consolidation.auto_gate``) first and exits 0
quietly when a pass is not yet due, so the cron can fire as often as hourly and
the pass lands on use rather than on the calendar. ``--ignore-gate`` forces the
pass, which is what a hand-run recovery wants. See ``docs/OPERATIONS.md``.

``--dry-run`` previews the pass this entry point would run: the model is asked
for its proposals and the summary is logged, but no memory file, commit,
watermark or gate state is written. The gate still applies, so add
``--ignore-gate`` to preview a pass that is not yet due. Any other flag is an
error (exit 2, usage on stderr): this entry point used to ignore what it did
not recognise, and a mistyped or unsupported flag then ran the real pass.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime

from palinode.core.config import config
from palinode.consolidation import activity_gate
from palinode.consolidation.runner import run_consolidation, run_nightly
from palinode.consolidation.run_lock import ConsolidationAlreadyRunning

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("palinode.consolidation.cron")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the entry point's flags; an unrecognised one exits 2 with usage.

    ``allow_abbrev=False`` because a prefix that argparse would otherwise
    expand (``--dry`` to ``--dry-run``, ``--night`` to ``--nightly``) is one
    more way for a line to mean something other than what was typed.
    """
    parser = argparse.ArgumentParser(
        prog="python -m palinode.consolidation.cron",
        description="Run a scheduled consolidation pass: the weekly full "
                    "compaction, or the lightweight nightly with --nightly. "
                    "The activity gate decides whether a pass is due.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--nightly", action="store_true",
        help="Run the nightly pass (UPDATE/SUPERSEDE, per-project watermark) "
             "instead of the weekly one.",
    )
    parser.add_argument(
        "--days", type=int, default=None, metavar="N",
        help="Weekly: the lookback window in days. Nightly: the catch-up "
             "bound, how far back a cold or failed watermark may reach. "
             "Defaults to the configured value.",
    )
    parser.add_argument(
        "--ignore-gate", action="store_true",
        help="Run even when the activity gate says a pass is not yet due.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview the pass and log what it would change. Writes no memory "
             "file, commit, watermark or gate state.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    # Before the enabled check: a flag this entry point does not know is an
    # error whatever the config says, and --help must answer on any host.
    args = _parse_args(argv)

    if not config.consolidation.enabled:
        logger.info("Consolidation is disabled in config. Exiting.")
        sys.exit(0)

    nightly = args.nightly
    dry_run = args.dry_run
    # Weekly: the lookback window. Nightly: the catch-up bound — see the
    # module docstring. None means the configured value.
    lookback = args.days

    mode = "nightly" if nightly else "weekly"

    if not args.ignore_gate:
        decision = activity_gate.evaluate(mode)
        if not decision.should_run:
            # One line, with both numerators and both denominators: an operator
            # asking "why didn't it run last night" gets the answer from the
            # cron log alone, without reconstructing the state file by hand.
            logger.info(
                "Skipping %s consolidation — %s%s",
                mode,
                decision.reason,
                # A preview that previews nothing needs to say how to get one.
                "; nothing to preview — add --ignore-gate to preview a forced pass"
                if dry_run
                else "",
            )
            sys.exit(0)

    if dry_run:
        logger.info(
            "Dry run — previewing the %s pass; no memory file, commit, "
            "watermark or gate state will be written",
            mode,
        )

    if nightly:
        # Said on every run, because the number in the cron line did not change
        # when its meaning did: an operator reading this log after an upgrade
        # must not conclude the pass is still reading a 3-day window.
        logger.info(
            "Starting nightly consolidation — per-project watermark selection; "
            "%s days is the catch-up bound (how far back a cold or failed mark "
            "may reach), not a lookback window",
            lookback if lookback is not None else "the configured",
        )
    else:
        logger.info(f"Starting {mode} consolidation (lookback: {lookback or 'config default'} days)...")

    started_at = datetime.now(UTC)
    try:
        if nightly:
            result = run_nightly(lookback_days=lookback, dry_run=dry_run)
        else:
            result = run_consolidation(lookback_days=lookback, dry_run=dry_run)
    except ConsolidationAlreadyRunning as error:
        # The history is of scheduled attempts. A refused preview is not one,
        # and the runner records nothing for a dry run either.
        if not dry_run:
            activity_gate.record_outcome(
                mode,
                started_at=started_at,
                finished_at=datetime.now(UTC),
                status="lock_refused",
                lookback_days=lookback,
                error=f"{type(error).__name__}: {error}",
            )
        logger.error("%s", error)
        raise SystemExit(1) from None

    # An inert target is the one outcome the summary dict cannot make loud
    # enough on its own: the cron log carried `projects_compacted: 0,
    # projects_skipped: 0, status: success` for 79 consecutive nightly runs
    # while the only project group in the store was being dropped for having no
    # fact markers. A WARNING is what an operator greps for.
    untagged = result.get("skipped_untagged_projects") or []
    if untagged:
        logger.warning(
            "%d project group(s) contributed nothing: the target document carries "
            "no <!-- fact:... --> markers, so consolidation had no facts to "
            "address — %s. To fix, %s.",
            len(untagged),
            ", ".join(untagged),
            result.get("untagged_remediation")
            or "run `palinode bootstrap-ids --file projects/<project>-status.md`",
        )

    if dry_run:
        logger.info(f"Dry run complete — nothing was applied: {result}")
    else:
        logger.info(f"Consolidation complete: {result}")


if __name__ == "__main__":
    main()
