"""Test helpers for the hook tests: installed-hook drift (ADR-023), policy stubs."""
from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from palinode.hooks import content_sha256, hook_version
from palinode.hooks import installed


def ship(monkeypatch: pytest.MonkeyPatch, name: str, content: str, released: str = "0.20.0") -> None:
    """Record ``content`` as a version of script ``name`` some release shipped.

    A fixture's "older release" copy is made-up content, so without this the
    manifest would not know it and the copy would be ``edited``, not ``stale``.
    """
    real = installed._shipped

    def shipped(script: str) -> dict[str, dict]:
        known = dict(real(script))
        if script == name:
            sha = content_sha256(content)
            known[sha] = {"sha256": sha, "version": hook_version(content), "released": released}
        return known

    monkeypatch.setattr(installed, "_shipped", shipped)


#: Defines ``check_policy(data)`` for a recording ``curl`` stub: post a
#: ``/controls/check`` body to :func:`policy_check_server` and return its
#: decision. Standard library only, so the stub can run as ``python -IS`` and
#: start without importing palinode.
STUB_POLICY_CHECK = """
def check_policy(data):
    import http.client, json, os
    port = int(os.environ["STUB_POLICY_PORT"])
    policy = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    store = {"X-Palinode-Dir": os.environ["PALINODE_DIR"]}
    policy.request("POST", "/", body=data.encode(), headers=store)
    answer = policy.getresponse()
    assert answer.status == 200, answer.read()
    return json.loads(answer.read())
"""


@contextlib.contextmanager
def policy_check_server() -> Iterator[int]:
    """Serve the real capture-policy evaluator over HTTP in this process.

    Yields the port. A ``curl`` stub that imported palinode to evaluate the
    policy itself paid a cold import of the package on every call; one that
    forwards the request here (:data:`STUB_POLICY_CHECK`) does not. The
    decision is the same: :func:`evaluate_capture_policy` on the request body,
    against the persisted controls of the store the test has configured. The
    stub names the store its hook was given, and a request for any other store
    is refused, so a test cannot be answered from the wrong one.
    """
    from palinode.core.capture_policy import evaluate_capture_policy
    from palinode.core.config import config

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 — the http.server hook name
            body = self.rfile.read(int(self.headers["Content-Length"]))
            store = self.headers.get("X-Palinode-Dir", "")
            if os.path.realpath(store) != os.path.realpath(config.memory_dir):
                self.send_error(409, f"stub store {store} is not {config.memory_dir}")
                return
            answer = json.dumps(evaluate_capture_policy(**json.loads(body)).public()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
