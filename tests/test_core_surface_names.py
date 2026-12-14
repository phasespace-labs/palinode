"""Text served on the core tool surface names only tools that surface has.

The core surface is a boundary: a tool outside it is not listed, and an agent
cannot call what it cannot see. So everything an agent on core reads (the tool
descriptions, the connection instructions, the session-start hint, and what
the recall hook and the plugin core inject) must point at core tools or at the
CLI, never at a tool the agent cannot reach. The recall deadline line once
said "call palinode_resolve", which core does not list.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from palinode import mcp
from palinode.cli.init import CLAUDE_MD_BLOCK, PALINODE_SESSION_SKILL
from palinode.core.context_prime import PALINODE_HINT
from palinode.core.framing import MEMORY_IS_DATA

REPO_ROOT = Path(__file__).parent.parent
TOOL_NAME = re.compile(r"\bpalinode_[a-z_]+\b")


def _non_core_names(text: str) -> set[str]:
    every = {t.name for t in mcp._all_tools()}
    return {n for n in TOOL_NAME.findall(text) if n in every and n not in mcp.CORE_TOOL_NAMES}


@pytest.fixture
def core_surface(monkeypatch):
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "core")
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)


def test_core_tool_descriptions_and_schemas(core_surface):
    tools = asyncio.run(mcp.list_tools())
    assert {t.name for t in tools} == set(mcp.CORE_TOOL_NAMES)
    for tool in tools:
        served = (tool.description or "") + json.dumps(tool.input_schema or {})
        assert not _non_core_names(served), (tool.name, _non_core_names(served))


@pytest.mark.parametrize("client", ["claude-code", "codex", "some-bot"])
def test_connection_instructions(core_surface, client):
    assert not _non_core_names(mcp._instructions_for_client(client))


def test_session_start_hint_and_frame():
    assert not _non_core_names(PALINODE_HINT + MEMORY_IS_DATA)


def test_the_recall_hook_text():
    script = (REPO_ROOT / "palinode" / "hooks" / "scripts" / "palinode-user-prompt-submit.sh").read_text()
    injected = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))
    assert not _non_core_names(injected)


def test_the_plugin_core_text():
    source = (REPO_ROOT / "plugins" / "core" / "src" / "index.ts").read_text()
    # String literals only: comments may name any tool.
    code = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$", "", code)
    literals = "\n".join(re.findall(r'"(?:[^"\\]|\\.)*"|`(?:[^`\\]|\\.)*`', code))
    assert not _non_core_names(literals)


def test_what_init_writes_for_the_agent():
    # The CLAUDE.md block and the palinode-session skill are read by the agent.
    assert not _non_core_names(CLAUDE_MD_BLOCK)
    assert not _non_core_names(PALINODE_SESSION_SKILL)
