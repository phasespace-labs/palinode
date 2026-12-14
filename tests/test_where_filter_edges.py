"""Edges of ``where`` on the listing: each rule reaches ``GET /list``, and the MCP argument.

The rules themselves (timestamps as instants, a bare date as a UTC day, which
spellings are dates, whitespace around a date, extreme values, non-scalar values)
are checked exhaustively on the matcher in ``test_where_matcher.py``, against the
front matter as the listing reads it and as the index holds it. This file checks
that ``GET /list`` hands that matcher what the file holds, for at least one case of
every rule: a value written as a YAML timestamp and one a save wrote as text, a
record whose extreme value would raise in a matcher that did not guard it (the
route swallows an error per file, so a raise would drop the record without a
word), and several entries that must all hold. ``test_search_where_edges.py``
checks the same cases on search and the recency listing, against the same store.

The ``palinode_list`` ``where`` argument is a list, a bare string or a JSON-string
array; an object or an item that is not a string is refused naming the problem,
with no request made. The full matrix of argument shapes is here;
``test_search_where_edges.py`` checks that ``palinode_search`` is wired to the same
handling.

Real SQLite through ``TestClient`` in lexical retrieval mode, so no embedder is
involved. The store is built once per module and only read; each test points the
config at it again, since the suite's per-test isolation points it elsewhere.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from palinode import mcp
from palinode.api import server
from palinode.core import embedder, store
from palinode.core.config import config
from palinode.indexer import reconcile
from palinode.indexer.index_file import index_file

_KEYWORD = "harborlight"


def point_config_at(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lexical retrieval over the store at *root*, with no model reachable."""
    monkeypatch.setattr(config, "memory_dir", str(root))
    monkeypatch.setattr(config, "db_path", str(root / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    no_model = Mock(side_effect=AssertionError("a model was contacted"))
    monkeypatch.setattr(embedder, "embed", no_model)
    monkeypatch.setattr(embedder, "embed_many", no_model)
    monkeypatch.setattr(reconcile, "get_ollama_client", no_model)


def _write(root: Path, slug: str, front_matter: str) -> str:
    """A record written by hand, then indexed; returns its memory-relative path."""
    path = root / "insights" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nid: insights-{slug}\ncategory: insights\ntype: Insight\n"
        f"{front_matter}---\n\n{_KEYWORD} note {slug}\n",
        encoding="utf-8",
    )
    index_file(str(path))
    return f"insights/{slug}.md"


def _save(client, slug: str, metadata: dict) -> str:
    server._rate_counters.clear()
    body = {"content": f"{_KEYWORD} note {slug}", "type": "Insight", "slug": slug,
            "metadata": metadata}
    response = client.post("/save", json=body)
    assert response.status_code == 200, response.text
    return response.json()["rel_path"]


# ── the store every surface reads ───────────────────────────────────────────
#
# One key per rule, so the records of one rule never answer an entry of another.

_EARLY = "0001-01-01T00:00+01:00"
_LATE = "9999-12-31T23:59-01:00"
_ON_THE_DAY = "2026-10-12T05:00:00Z"

# Written by hand: what only a YAML parser could produce, and quoted text.
_WRITTEN = {
    # an instant, as YAML timestamps
    "due-yaml-naive": "due: 2026-03-01 10:00:00\n",
    "due-yaml-utc": "due: 2026-03-01T10:00:00Z\n",
    "due-yaml-plus-two": "due: 2026-03-01T12:00:00+02:00\n",
    # a list of timestamps, the second with no offset
    "dues-many": "dues:\n- 2026-03-01T10:00:00Z\n- 2026-04-01 10:00:00\n",
    "dues-one": "dues: 2026-05-01T10:00:00Z\n",
    # the spellings a date takes
    "day-date": "day: 2026-10-12\n",
    "day-text-date": 'day: "2026-10-12"\n',
    "day-midnight-utc": "day: 2026-10-12T00:00:00Z\n",
    "day-midnight-naive": "day: 2026-10-12 00:00:00\n",
    "day-ten": "day: 2026-10-12T10:00:00Z\n",
    "day-last-second": "day: 2026-10-12T23:59:59Z\n",
    "day-next-day": "day: 2026-10-13T00:00:00Z\n",
    "day-compact": "day: 20261012\n",
    "day-week": "day: 2026-W42\n",
    # a list with one element on the day
    "ld-middle": "ld:\n- 2026-10-11T23:59:59Z\n- 2026-10-12T08:00:00Z\n- 2026-10-13T00:00:00Z\n",
    "ld-by-offset": 'ld:\n- "2026-10-12T00:30+02:00"\n- "2026-10-13T01:00+02:00"\n',
    "ld-none": "ld:\n- 2026-10-11T23:59:59Z\n- 2026-10-13T00:00:00Z\n",
    # the last microsecond of a day, and fractions of a second
    "mic-last": "mic: 2026-10-12T23:59:59.999999Z\n",
    "mic-next": "mic: 2026-10-13T00:00:00Z\n",
    "frac-half": "frac: 2026-10-12T10:00:00.500000Z\n",
    "frac-half-offset": 'frac: "2026-10-12T12:00:00.5+02:00"\n',
    "frac-whole": "frac: 2026-10-12T10:00:00Z\n",
    # an invalid date, and an hour without minutes, are text
    "bad-same": 'bad: "2026-02-30"\n',
    "bad-timed": 'bad: "2026-02-30T10:00:00Z"\n',
    "bad-march": 'bad: "2026-03-02"\n',
    "hr-hour": 'hr: "2026-10-12T10"\n',
    "hr-full": "hr: 2026-10-12T10:00:00Z\n",
    # values whose UTC reading overflows the calendar, alone and beside a date
    "x-on-the-day": f"status: open\nx: {_ON_THE_DAY}\n",
    "x-elsewhere": "status: open\nx: 2026-10-13T05:00:00Z\n",
    "x-early": f'status: open\nx: "{_EARLY}"\n',
    "x-early-then-day": f'status: open\nx:\n- "{_EARLY}"\n- {_ON_THE_DAY}\n',
    "x-day-then-early": f'status: open\nx:\n- {_ON_THE_DAY}\n- "{_EARLY}"\n',
    "x-late": f'status: open\nx: "{_LATE}"\n',
    "x-late-then-day": f'status: open\nx:\n- "{_LATE}"\n- {_ON_THE_DAY}\n',
    "x-day-then-late": f'status: open\nx:\n- {_ON_THE_DAY}\n- "{_LATE}"\n',
    # whitespace around a date, a timestamp, junk and a blank
    "pad-trail-date": 'pad: "2026-10-12 "\n',
    "pad-lead-date": 'pad: " 2026-10-12"\n',
    "pad-lead-timed": 'pad: " 2026-10-12T10:00:00Z"\n',
    "pad-newline-timed": 'pad: "2026-10-12T10:00\\n"\n',
    "pad-offset": 'pad: "2026-10-12T10:00:00 +02:00"\n',
    "pad-junk": 'pad: "2026-10-12T10:00x"\n',
    "pad-blank": 'pad: "   "\n',
    "pad-date": "pad: 2026-10-12\n",
    "pad-ten": "pad: 2026-10-12T10:00:00Z\n",
    "label-ready": 'label: "ready "\n',
    # non-scalar values
    "owner-null": "owner:\n",
    "meta-mapping": "meta:\n  name: alice\n",
    "rev-mappings": "reviewers:\n- name: alice\n- name: bob\n",
    "rev-mixed": "reviewers:\n- alice\n- name: bob\n- null\n- - carol\n",
}
# Saved through `POST /save`, which writes the value as quoted text.
_SAVED = {
    "due-text-naive-T": "2026-03-01T10:00:00",
    "due-text-naive-space": "2026-03-01 10:00:00",
    "due-text-offset": "2026-03-01T10:00:00+00:00",
    "due-other": "2026-03-01T10:00:01+00:00",
}

_THE_INSTANT = [
    "due-yaml-naive", "due-yaml-utc", "due-yaml-plus-two",
    "due-text-naive-T", "due-text-naive-space", "due-text-offset",
]
_THE_DAY = ["day-date", "day-text-date", "day-midnight-utc", "day-midnight-naive",
            "day-ten", "day-last-second"]
_MIDNIGHT = ["day-date", "day-text-date", "day-midnight-utc", "day-midnight-naive"]
_ALL_X = [name for name in _WRITTEN if name.startswith("x-")]
_X_ON_THE_DAY = ["x-on-the-day", "x-early-then-day", "x-day-then-early",
                 "x-late-then-day", "x-day-then-late"]
_PAD_THE_DAY = ["pad-trail-date", "pad-lead-date", "pad-date", "pad-lead-timed",
                "pad-newline-timed", "pad-ten", "pad-offset"]
_PAD_TEN = ["pad-lead-timed", "pad-newline-timed", "pad-ten"]

# Per rule, `(entries, names selected)`; every entry must hold.
CASES: dict[str, list[tuple[tuple[str, ...], list[str]]]] = {
    "instant": [
        (("due=2026-03-01T10:00:00Z",), _THE_INSTANT),
        (("due=2026-03-01 12:00:00+02:00",), _THE_INSTANT),
        (("due=2026-03-01T10:00:00",), _THE_INSTANT),
        (("due=2026-03-01T10:00:02Z",), []),
        (("due=2026-03-01T10:00:00+02:00",), []),
        (("dues=2026-04-01 11:00:00+01:00",), ["dues-many"]),
    ],
    "date": [
        (("day=2026-10-12",), _THE_DAY),
        (("day=2026-10-12T02:00:00+02:00",), _MIDNIGHT),
        (("day=2026-10-12T10:00:00Z",), ["day-ten"]),
        (("day=20261012",), ["day-compact"]),
        (("day=2026-W42",), ["day-week"]),
        (("ld=2026-10-12",), ["ld-middle", "ld-by-offset"]),
        (("mic=2026-10-12",), ["mic-last"]),
        (("frac=2026-10-12T10:00:00.5Z",), ["frac-half", "frac-half-offset"]),
        (("bad=2026-02-30",), ["bad-same"]),
        (("bad=2026-03-02",), ["bad-march"]),
        (("hr=2026-10-12T10",), ["hr-hour"]),
        (("hr=2026-10-12",), ["hr-full"]),
    ],
    "extreme": [
        (("status=open",), _ALL_X),
        (("x=2026-10-12",), _X_ON_THE_DAY),
        (("status=open", "x=2026-10-12"), _X_ON_THE_DAY),
        (("x=2026-10-12", "status=resolved"), []),
        ((f"x={_EARLY}",), ["x-early", "x-early-then-day", "x-day-then-early"]),
        ((f"x={_LATE}",), ["x-late", "x-late-then-day", "x-day-then-late"]),
    ],
    "whitespace": [
        (("pad= 2026-10-12",), _PAD_THE_DAY),
        (("pad=2026-10-12T00:00:00Z",), ["pad-trail-date", "pad-lead-date", "pad-date"]),
        (("pad=2026-10-12T10:00 ",), _PAD_TEN),
        (("pad=2026-10-12T08:00:00Z",), ["pad-offset"]),
        (("pad=2026-10-12T10:00x",), ["pad-junk"]),
        (("pad=   ",), ["pad-blank"]),
        (("label=ready",), []),
        (("label=ready ",), ["label-ready"]),
    ],
    "non-scalar": [
        (("owner=None",), []),
        (("meta=name: alice",), []),
        (("reviewers=alice",), ["rev-mixed"]),
        (("reviewers=name",), []),
        (("reviewers={'name': 'alice'}",), []),
    ],
}


def build_store(root: Path) -> dict[str, str]:
    """Write, save and index every record under *root*; name -> memory-relative path."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        point_config_at(root, monkeypatch)
        store.init_db()
        paths = {name: _write(root, name, fm) for name, fm in _WRITTEN.items()}
        with TestClient(server.app, raise_server_exceptions=False) as client:
            for name, due in _SAVED.items():
                paths[name] = _save(client, name, {"due": due})
        server._rate_counters.clear()
    return paths


def mismatches(found_for, paths: dict[str, str], rule: str) -> list[str]:
    """Each case of *rule* whose selection differs, as ``entries: expected / found``."""
    by_path = {path: name for name, path in paths.items()}
    wrong = []
    for entries, expected in CASES[rule]:
        found = sorted(by_path.get(path, path) for path in found_for(entries))
        if found != sorted(expected):
            wrong.append(f"{list(entries)!r}: expected {sorted(expected)}, found {found}")
    return wrong


@pytest.fixture(scope="module")
def edge_store(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    root = tmp_path_factory.mktemp("where-edges")
    return root, build_store(root)


@pytest.fixture()
def api(edge_store, monkeypatch):
    point_config_at(edge_store[0], monkeypatch)
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client
    server._rate_counters.clear()


def _listed(api, entries: tuple[str, ...]) -> list[str]:
    response = api.get("/list", params={"where": list(entries)})
    assert response.status_code == 200, f"{entries!r}: {response.text}"
    return [row["file"] for row in response.json()]


@pytest.mark.parametrize("rule", CASES)
def test_list_selects_what_the_matcher_selects(api, edge_store, rule):
    """Each rule holds on ``GET /list``: kills the route reading a value other than
    the parsed file, dropping a record whose value would raise, or joining entries
    by ``or``."""
    wrong = mismatches(lambda entries: _listed(api, entries), edge_store[1], rule)

    assert not wrong, "\n".join(wrong)


def test_the_store_holds_every_record(api, edge_store):
    """A guard for the test above: a record that failed to index would make an
    empty expectation pass."""
    paths = edge_store[1]
    listed = set(_listed(api, ()))

    assert set(paths.values()) <= listed
    assert len(paths) == len(_WRITTEN) + len(_SAVED)


# ── the MCP argument ────────────────────────────────────────────────────────

class _Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=[])


@pytest.fixture()
def wire(monkeypatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(mcp, "_http_transport", httpx.MockTransport(recorder.handle))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)
    return recorder


def _list_with(where) -> str:
    return asyncio.run(mcp._dispatch_tool("palinode_list", {"where": where}))[0].text


def _sent_where(wire: _Recorder) -> list[str]:
    return wire.requests[-1].url.params.get_list("where")


def test_a_bare_string_is_one_entry(wire):
    """Kills the bare string being iterated into characters."""
    _list_with("status=open")

    assert _sent_where(wire) == ["status=open"]


def test_a_json_string_array_is_decoded_into_its_entries(wire):
    """Kills ``coerce_str_array`` being dropped from the where argument."""
    _list_with('["status=open", "kind=note"]')

    assert _sent_where(wire) == ["status=open", "kind=note"]


@pytest.mark.parametrize("empty", [None, [], "[]", ""], ids=["none", "list", "json", "text"])
def test_an_empty_where_sends_no_filter(wire, empty):
    """Kills an empty argument being sent, which would change the request key."""
    _list_with(empty)

    assert len(wire.requests) == 1
    assert _sent_where(wire) == []


@pytest.mark.parametrize(
    "where",
    [
        {"status": "open"},
        {"status=open": "x"},
        '{"status": "open"}',
        '"status=open"',
        "status",
        '["status"]',
    ],
    ids=["object", "object-keyed-like-an-entry", "json-object", "json-string",
         "bare-key", "json-array-bare-key"],
)
def test_a_where_that_is_not_a_list_of_entries_is_refused_before_any_request(wire, where):
    """Kills the list check being dropped (an object keyed like an entry would
    pass the parser and be sent) or the entry check being dropped."""
    text = _list_with(where)

    assert text.startswith("Error:")
    assert wire.requests == []


@pytest.mark.parametrize(
    "item",
    [123, None, True, 1.5, ["status=open"], {"status": "open"}],
    ids=["int", "null", "bool", "float", "list", "mapping"],
)
def test_a_non_string_item_is_refused_before_any_request(wire, item):
    """Kills the items being stringified into an entry that passes the parser."""
    text = _list_with(["status=open", item])

    assert text.startswith("Error:")
    assert wire.requests == []
