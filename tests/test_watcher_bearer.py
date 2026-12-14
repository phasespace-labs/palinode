"""The watcher's ``/generate-summaries`` calls carry the API bearer.

The API's bearer middleware has no loopback exemption. Before this, a
watcher on a token-protected API got 401 on every ``/generate-summaries``
call, so deferred descriptions were never filled. These tests drive the
watcher against a real local HTTP server and check the header it receives.
"""
from __future__ import annotations

import http.server
import threading

import pytest

from palinode.core.config import config
from palinode.indexer import watcher


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str | None]] = []

    def do_POST(self) -> None:  # noqa: N802 (http.server API)
        type(self).seen.append((self.command, self.path, self.headers.get("Authorization")))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args) -> None:  # keep test output quiet
        pass


@pytest.fixture
def recorder(monkeypatch):
    _Recorder.seen = []
    server = http.server.HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(config.services.api, "host", "127.0.0.1")
    monkeypatch.setattr(config.services.api, "port", server.server_address[1])
    try:
        yield _Recorder
    finally:
        server.shutdown()
        server.server_close()


def _fill_once() -> None:
    handler = watcher.PalinodeHandler()
    try:
        handler._description_pending.append("/nonexistent/a.md")
        handler._fill_pending_descriptions()
    finally:
        handler.shutdown()


def test_description_retry_sends_the_bearer_when_a_token_is_set(recorder, monkeypatch):
    monkeypatch.delenv("PALINODE_API_TOKEN_FILE", raising=False)
    monkeypatch.setenv("PALINODE_API_TOKEN", "watcher-test-token")

    _fill_once()

    assert recorder.seen == [("POST", "/generate-summaries", "Bearer watcher-test-token")]


def test_description_retry_reads_the_token_file(recorder, monkeypatch, tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("file-token\n", encoding="utf-8")
    monkeypatch.delenv("PALINODE_API_TOKEN", raising=False)
    monkeypatch.setenv("PALINODE_API_TOKEN_FILE", str(token_file))

    _fill_once()

    assert recorder.seen == [("POST", "/generate-summaries", "Bearer file-token")]


def test_no_authorization_header_without_a_token(recorder, monkeypatch):
    monkeypatch.delenv("PALINODE_API_TOKEN", raising=False)
    monkeypatch.delenv("PALINODE_API_TOKEN_FILE", raising=False)

    _fill_once()

    assert recorder.seen == [("POST", "/generate-summaries", None)]


def test_summary_trigger_request_carries_the_bearer(monkeypatch):
    """The debounced summary trigger builds its request the same way."""
    monkeypatch.delenv("PALINODE_API_TOKEN_FILE", raising=False)
    monkeypatch.setenv("PALINODE_API_TOKEN", "watcher-test-token")

    req = watcher._generate_summaries_request("http://127.0.0.1:6340/generate-summaries")

    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer watcher-test-token"
