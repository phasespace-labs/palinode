"""
Check: mcp_tool_surface

Reports the MCP tool surface this install serves and what each surface costs
in tool schemas. A client that loads every schema at session start pays that
cost whether or not it calls a tool, so the number belongs where an operator
looks: ``full`` serves every tool for several times the tokens of ``core``.

Tokens are estimated at 4 characters per token over each tool's serialized
definition, the same estimate the schema-size tests use.

Severity: info. Always passes; it is a report, not a finding.
"""
from __future__ import annotations

import os

from palinode.diagnostics.registry import register
from palinode.diagnostics.types import CheckResult, DoctorContext

_NAME = "mcp_tool_surface"


def _estimate(tools) -> int:
    return round(sum(len(tool.model_dump_json()) for tool in tools) / 4)


@register(tags=("fast",))
def mcp_tool_surface(ctx: DoctorContext) -> CheckResult:
    """Report the configured surface and the schema cost of core and full."""
    from palinode import mcp

    everything = mcp._all_tools()
    core = [tool for tool in everything if tool.name in mcp.CORE_TOOL_NAMES]
    configured = os.environ.get("PALINODE_MCP_SURFACE") or ctx.config.tool_surface
    source = "PALINODE_MCP_SURFACE" if os.environ.get("PALINODE_MCP_SURFACE") else "config"
    costs = {"core": (len(core), _estimate(core)), "full": (len(everything), _estimate(everything))}
    count, tokens = costs.get(str(configured).strip().lower(), costs["core"])
    return CheckResult(
        name=_NAME,
        severity="info",
        passed=True,
        message=(
            f"MCP tool surface: {configured} ({source}), {count} tools, ~{tokens} schema tokens. "
            f"core: {costs['core'][0]} tools, ~{costs['core'][1]} tokens; "
            f"full: {costs['full'][0]} tools, ~{costs['full'][1]} tokens. "
            "An HTTP client can narrow a full server to core with the X-Palinode-Surface header."
        ),
    )
