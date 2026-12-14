import os
import httpx
from typing import Any
from palinode.core.auth import load_api_token
from palinode.core.config import config
from palinode.core.defaults import (
    CONSOLIDATION_TIMEOUT_SECONDS,
    SAVE_SOURCE_HEADER,
    SAVE_TIMEOUT_SECONDS,
    SESSION_END_TIMEOUT_SECONDS,
    _SESSION_END_TIMEOUT_SENTINEL,
)
from palinode.core.operations import LIST as LIST_SPEC
from palinode.core.operations import PROJECT_INIT as PROJECT_INIT_SPEC
from palinode.core.operations import READ as READ_SPEC
from palinode.core.operations import SAVE as SAVE_SPEC
from palinode.core.operations import SEARCH as SEARCH_SPEC
from palinode.core.operations import SESSION_END as SESSION_END_SPEC
from palinode.core.operations import build_payload

# Cross-surface drift guard: all three entry points (CLI, MCP, hook) must
# use SESSION_END_TIMEOUT_SECONDS from defaults.  If the sentinel changes without
# this module being updated, this assertion fires at import time.
assert SESSION_END_TIMEOUT_SECONDS == _SESSION_END_TIMEOUT_SENTINEL or os.environ.get(
    "PALINODE_SESSION_END_TIMEOUT"
), (
    f"SESSION_END_TIMEOUT_SECONDS ({SESSION_END_TIMEOUT_SECONDS}) differs from sentinel "
    f"({_SESSION_END_TIMEOUT_SENTINEL}) without PALINODE_SESSION_END_TIMEOUT override — "
    "update cli/_api.py or defaults.py to keep their timeout defaults in sync"
)

# Re-exported for CLI commands that need to catch API errors without
# importing httpx directly (ADR-010: HTTP-layer monopoly).
#
# Keep this list complete. `session_end.py` imported httpx directly for years
# solely because `ReadTimeout` was missing here — the monopoly held on the call
# path (it goes through `api_client`), but the *exception* surface had a hole,
# so the one command that needed to distinguish a timeout had nowhere to get
# the name. An adapter that hides the transport has to hide all of it.
#
# `ReadTimeout` is a `RequestError` subclass, so a handler that wants the
# specific message must catch it *before* `RequestError`.
HTTPStatusError = httpx.HTTPStatusError


def api_error_detail(exc: HTTPStatusError) -> str:
    """The API's own refusal text: a string ``detail``, or a validation list."""
    try:
        detail = exc.response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, list):
        detail = "; ".join(
            str(item.get("msg", item)) if isinstance(item, dict) else str(item)
            for item in detail
        )
    return str(detail) if detail else exc.response.text or "no detail"
RequestError = httpx.RequestError
ReadTimeout = httpx.ReadTimeout


# ── Budgets for routes that outlive the default request timeout ──────────────
#
# The client default below (30 s) is a budget for the deterministic routes.
# Consolidation is not one, and it is not a CLI-only problem: MCP posts the
# same route. The budget and its ``PALINODE_CONSOLIDATE_TIMEOUT`` override
# therefore live in ``core.defaults`` with the rest of the cross-surface
# contract (ADR-010) and are re-exported here, so the CLI keeps reading it
# through this module's attribute — which is what makes a test (or an
# operator's override) visible to both the request and the timeout message.

#: Store-wide deterministic sweeps (``/bootstrap-fact-ids``): no model call,
#: but one parse + rewrite + git commit per memory file, so wall time scales
#: with the store rather than with any fixed budget. 600 s matches ``/reindex``,
#: the other whole-store sweep.
STORE_SWEEP_TIMEOUT_SECONDS: float = 600.0


def _client_headers() -> dict[str, str]:
    """Default headers for every CLI request to the API server.

    ADR-010: the source header is the surface attribution the API falls back
    to when a body doesn't set ``source``. The bearer is added whenever
    ``PALINODE_API_TOKEN`` / ``PALINODE_API_TOKEN_FILE`` resolves to a token —
    the same loader the API's ``BearerAuthMiddleware`` is configured from. The
    middleware has no loopback exemption, so without this every
    ``palinode <cmd>`` 401'd against a token-protected API.
    """
    headers = {SAVE_SOURCE_HEADER: "cli"}
    token = load_api_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class PalinodeAPI:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        # PALINODE_API is the CLI's own override. PALINODE_API_URL is the name
        # the hooks and plugins read, so a client set up for those reaches
        # the same server here instead of falling through to the bind address.
        self.base_url = (
            os.environ.get("PALINODE_API")
            or os.environ.get("PALINODE_API_URL")
            or f"http://{config.services.api.host}:{config.services.api.port}"
        )
        # A whole client may be injected, or just a transport (tests hand in a
        # transport that dispatches to an in-process ASGI app so the default
        # headers — source attribution, bearer — are the ones under test).
        self.client = client or httpx.Client(
            base_url=self.base_url,
            timeout=30.0,
            headers=_client_headers(),
            transport=transport,
        )

    def search(
        self,
        query: str,
        limit: int | None = None,
        category: str | None = None,
        context: list[str] | None = None,
        threshold: float | None = None,
        since_days: int | None = None,
        types: list[str] | None = None,
        min_priority: int | None = None,
        date_after: str | None = None,
        date_before: str | None = None,
        include_daily: bool | None = None,
        where: list[str] | None = None,
        include_telemetry: bool | None = None,
        tier: str | None = None,
        resolve: str | None = None,
        receipt: bool = False,
        include_other_projects: bool | None = None,
        include_retired: bool | None = None,
    ) -> list[dict[str, Any]] | tuple[list[dict[str, Any]], dict[str, Any] | None, dict[str, Any]]:
        """Search memory. ``receipt=True`` returns ``(results, receipt, applied)`` instead.

        The receipt is the delivery receipt (``palinode.core.receipt``) for
        this response, and ``applied`` the ``project`` / ``project_resolved_by``
        the server reports it scoped the search to. A bare list back from the
        server means an API older than receipts: the receipt is then ``None``,
        ``applied`` is empty, and callers render without them.
        """
        # ADR-022: the search spec decides what reaches the API, the same rule
        # MCP uses. Unset (None) params are absent, so the server's defaults
        # apply, including `limit` when the caller did not set one.
        payload = build_payload(SEARCH_SPEC.params, {
            "query": query, "limit": limit, "category": category,
            "threshold": threshold, "since_days": since_days, "types": types,
            "min_priority": min_priority, "date_after": date_after,
            "date_before": date_before, "include_daily": include_daily,
            "where": where, "include_telemetry": include_telemetry,
            "tier": tier, "resolve": resolve,
            "include_other_projects": include_other_projects,
            "include_retired": include_retired,
        })
        # Not search parameters: the scope this surface resolved and the
        # receipt request. An empty context is a scope the caller decided on
        # ("no project"), not an unset parameter: it must reach the server,
        # because an absent context is what tells the server to apply its own
        # pinned project instead.
        if context is not None:
            payload["context"] = context
        if receipt:
            payload["receipt"] = True

        response = self.client.post("/search", json=payload)
        response.raise_for_status()
        data = response.json()
        if not receipt:
            return data
        if isinstance(data, dict):
            applied = {k: data[k] for k in ("project", "project_resolved_by") if k in data}
            return data.get("results") or [], data.get("receipt"), applied
        return data, None, {}

    def save(
        self,
        content: str,
        memory_type: str,
        entities: list[str] = None,
        title: str | None = None,
        source: str | None = None,
        sync: bool = False,
        project: str | None = None,
        slug: str | None = None,
        core: bool | None = None,
        confidence: float | None = None,
        priority: int | None = None,
        metadata: dict | None = None,
        external_refs: dict | None = None,
        update_policy: str | None = None,
        sources: list[dict] | None = None,
        path: str | None = None,
        claims: list[dict] | None = None,
        set_type: bool = False,
        epistemic: str | None = None,
        contradicts: list[str] | None = None,
        backed_by: list[str] | None = None,
    ) -> dict[str, Any]:
        # One inclusion rule, shared with MCP via the operation spec: a param
        # is sent when it is not None, so an explicitly-empty ``contradicts=[]``
        # reaches the server as the assertion the caller made rather than being
        # elided into "never specified". This used to read ``if contradicts:``
        # here and ``is not None`` in MCP — the same divergence the session_end
        # method below already carries a post-mortem for.
        # ADR-022: the save spec's inclusion rule (sent when not None).
        payload: dict = build_payload(
            SAVE_SPEC.params,
            {
                "content": content,
                "type": memory_type,
                "entities": entities,
                "title": title,
                # ADR-010: project is API-side sugar; the API expands it
                # into entities.
                "project": project,
                "source": source,
                "slug": slug,
                "path": path,
                "set_type": set_type,
                "core": core,
                "confidence": confidence,
                "priority": priority,
                "metadata": metadata,
                "external_refs": external_refs,
                "update_policy": update_policy,
                "epistemic": epistemic,
                "sources": sources,
                "claims": claims,
                "contradicts": contradicts,
                "backed_by": backed_by,
            },
        )
        params = {"sync": "true"} if sync else None
        response = self.client.post(
            "/save", json=payload, params=params, timeout=SAVE_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json()

    def get_status(self) -> dict[str, Any]:
        response = self.client.get("/status")
        response.raise_for_status()
        return response.json()

    def get_controls(self) -> dict[str, Any]:
        """Return the server-owned capture and recall control state."""
        response = self.client.get("/controls")
        response.raise_for_status()
        return response.json()

    def set_controls(self, **changes: Any) -> dict[str, Any]:
        """Update server-owned controls without maintaining a CLI-side copy."""
        payload = {key: value for key, value in changes.items() if value is not None}
        response = self.client.post("/controls", json=payload)
        response.raise_for_status()
        return response.json()

    def check_controls(
        self,
        action: str,
        *,
        cwd: str | None = None,
        project: str | None = None,
        source_path: str | None = None,
        automatic: bool = True,
    ) -> dict[str, Any]:
        """Preflight a control decision without sending capture content."""
        payload: dict[str, Any] = {"action": action, "automatic": automatic}
        if cwd is not None:
            payload["cwd"] = cwd
        if project is not None:
            payload["project"] = project
        if source_path is not None:
            payload["source_path"] = source_path
        response = self.client.post("/controls/check", json=payload)
        response.raise_for_status()
        return response.json()

    def read(self, file_path: str, meta: bool = False, tier: str | None = None) -> dict[str, Any]:
        """Read a memory file via the API.

        Returns ``{file, content, size_bytes, [frontmatter]}``.  When
        ``meta=True``, ``frontmatter`` is a parsed dict.  ADR-010.
        """
        from palinode.core.context_prime import ambient_cwd, resolve_context

        # ADR-022: the spec decides what reaches the API; an unset param is absent.
        params: dict = build_payload(READ_SPEC.params, {"file_path": file_path, "meta": meta, "tier": tier})
        params["project"] = resolve_context(cwd=ambient_cwd()).project or ""
        response = self.client.get("/read", params=params)
        response.raise_for_status()
        return response.json()

    def list_files(
        self,
        category: str | None = None,
        core_only: bool | None = None,
        include_retired_core: bool | None = None,
        where: list[str] | None = None,
        include_inbox: bool | None = None,
    ) -> list[dict[str, Any]]:
        """List memory files via the API.  ADR-010.

        ``include_retired_core`` keeps retired core memories (superseded,
        archived, expired …) in a ``core_only`` listing — the browse view's
        opt-in, off by default so the injection semantics are the fallback.
        """
        return self.list_files_scoped(
            category=category, core_only=core_only,
            include_retired_core=include_retired_core, where=where,
            include_inbox=include_inbox,
        )[0]

    def list_files_scoped(
        self,
        category: str | None = None,
        core_only: bool | None = None,
        include_retired_core: bool | None = None,
        where: list[str] | None = None,
        include_inbox: bool | None = None,
        project: str | None = None,
        include_other_projects: bool | None = None,
        sort: str | None = None,
        since_days: int | None = None,
        name: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """:meth:`list_files`, optionally scoped to ``project`` as search is.

        Returns ``(rows, withheld)``: ``withheld`` is how many records tagged
        to another project the scoped listing left out, which the API sends
        in a response header so the body stays the bare array. Zero when
        unscoped. ``include_other_projects`` keeps them, labelled.
        """
        rows, withheld, _ = self.list_files_window(
            category=category, core_only=core_only,
            include_retired_core=include_retired_core, where=where,
            include_inbox=include_inbox, project=project,
            include_other_projects=include_other_projects,
            sort=sort, since_days=since_days, name=name,
        )
        return rows, withheld

    def list_files_window(
        self,
        category: str | None = None,
        core_only: bool | None = None,
        include_retired_core: bool | None = None,
        where: list[str] | None = None,
        include_inbox: bool | None = None,
        project: str | None = None,
        include_other_projects: bool | None = None,
        sort: str | None = None,
        since_days: int | None = None,
        name: str | None = None,
    ) -> tuple[list[dict[str, Any]], int, int]:
        """:meth:`list_files_scoped`, plus how many undated records ``since_days`` left out."""
        from palinode.core.defaults import (
            LIST_OTHER_PROJECTS_WITHHELD_HEADER,
            LIST_UNDATED_WITHHELD_HEADER,
        )

        # ADR-022: the spec decides what reaches the API; an unset param is absent.
        params: dict = build_payload(LIST_SPEC.params, {
            "category": category, "core_only": core_only,
            "where": list(where) if where else None, "include_inbox": include_inbox,
            "include_other_projects": include_other_projects,
            "sort": sort, "since_days": since_days, "name": name,
        })
        if include_retired_core:
            params["include_retired_core"] = True
        if project:
            params["project"] = project
        response = self.client.get("/list", params=params)
        response.raise_for_status()

        def _count(header: str) -> int:
            try:
                return int(response.headers.get(header) or 0)
            except ValueError:
                return 0

        return (
            response.json(),
            _count(LIST_OTHER_PROJECTS_WITHHELD_HEADER),
            _count(LIST_UNDATED_WITHHELD_HEADER),
        )

    def lint(
        self,
        propose: bool = False,
        apply: bool = False,
        deep_contradictions: bool = False,
        max_llm_calls: int | None = None,
        similarity_threshold: float | None = None,
    ) -> dict[str, Any]:
        """Run the memory lint pass via the API.  ADR-010.

        ``propose`` adds the deterministic finding→operation proposal set (a dry
        run); ``apply`` runs the applicable proposals through the executor path.
        ``deep_contradictions`` includes the LLM-confirmed semantic pass so its
        findings can be proposed too.

        Raises ``RequestError`` if the API is unreachable; the CLI catches
        this to fall back to a local in-process lint pass.
        """
        params: dict[str, Any] = {}
        if propose:
            params["propose"] = "true"
        if apply:
            params["apply"] = "true"
        if deep_contradictions:
            params["deep_contradictions"] = "true"
            if max_llm_calls is not None:
                params["max_llm_calls"] = max_llm_calls
            if similarity_threshold is not None:
                params["similarity_threshold"] = similarity_threshold
        # Applying can archive documents and write commits; the propose pass may
        # run an LLM check. Both outlast the report-only timeout.
        timeout = 300.0 if (apply or deep_contradictions) else 30.0
        response = self.client.post("/lint", params=params or None, timeout=timeout)
        response.raise_for_status()
        return response.json()

    def resolve(
        self,
        query: str | None = None,
        ref: str | None = None,
        context: list[str] | None = None,
        intent: str | None = None,
        max_items: int | None = None,
        max_chars: int | None = None,
        include_retired: bool = False,
        project: str | None = None,
        include_other_projects: bool = False,
        prompt: bool = False,
    ) -> dict[str, Any]:
        """Bounded resolution via the API.  ADR-010.

        ``project`` is the caller's resolved project scope. The API may run on
        another machine, so the CLI resolves it locally and sends it.

        Raises ``RequestError`` if the API is unreachable; the CLI catches
        this and resolves in-process instead (the operation needs no model).
        """
        body: dict[str, Any] = {}
        if prompt:
            body["prompt"] = True
        if project:
            body["project"] = project
        if query:
            body["query"] = query
        if ref:
            body["ref"] = ref
        if context:
            body["context"] = list(context)
        if intent:
            body["intent"] = intent
        if max_items is not None:
            body["max_items"] = max_items
        if max_chars is not None:
            body["max_chars"] = max_chars
        if include_other_projects:
            body["include_other_projects"] = True
        if include_retired:
            body["include_retired"] = True
        response = self.client.post("/resolve", json=body, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def review(self, project: str | None = None, core: bool = False) -> dict[str, Any]:
        """Run the advisory project-memory review via the API.

        Raises ``RequestError`` if the API is unreachable; the CLI catches
        this to fall back to a local in-process review pass.
        """
        body: dict = {}
        if project:
            body["project"] = project
        if core:
            body["core"] = True
        response = self.client.post("/review", json=body, timeout=30.0)
        response.raise_for_status()
        return response.json()

    def corrections(
        self,
        project: str | None = None,
        since_days: int | None = None,
        scan: bool = False,
    ) -> dict[str, Any]:
        """List transcript-derived correction candidates via the API.

        ``scan`` runs a detection pass first. Both are read-only with respect to
        memory: a candidate is a proposal, and nothing here applies one.

        Raises ``RequestError`` if the API is unreachable; the CLI catches this
        to fall back to a local in-process read of the candidate queue.
        """
        body: dict = {"scan": scan}
        if project:
            body["project"] = project
        if since_days is not None:
            body["since_days"] = since_days
        response = self.client.post("/corrections", json=body, timeout=180.0)
        response.raise_for_status()
        return response.json()

    def correction_review(self, phase: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Call one phase of the correction contract (`preview`/`apply`/`dismiss`/`undo`).

        One method for four routes because they are one contract with one
        request shape per phase; a method each would be four copies of the
        same two lines. The 120 s budget matches ``/archive``: an apply writes
        a memory, saves a replacement, appends to a history sibling, flags
        dependents, pushes the status into the index and commits.
        """
        response = self.client.post(
            f"/corrections/{phase}", json=payload, timeout=120.0
        )
        response.raise_for_status()
        return response.json()

    def list_prompts(self, task: str | None = None) -> list[dict[str, Any]]:
        """List stored prompt versions.  ADR-010."""
        params: dict = {}
        if task:
            params["task"] = task
        response = self.client.get("/prompts", params=params)
        response.raise_for_status()
        return response.json()

    def get_prompt(self, name: str) -> dict[str, Any]:
        """Read a specific prompt by name.  ADR-010."""
        response = self.client.get(f"/prompts/{name}")
        response.raise_for_status()
        return response.json()

    def activate_prompt(self, name: str) -> dict[str, Any]:
        """Activate a prompt version.  ADR-010."""
        response = self.client.post(f"/prompts/{name}/activate")
        response.raise_for_status()
        return response.json()

    def ingest_inbox(self) -> dict[str, str]:
        """Process files in the inbox directory.  ADR-010."""
        response = self.client.post("/ingest", timeout=60.0)
        response.raise_for_status()
        return response.json()

    def ingest_url(self, url: str, name: str | None = None) -> dict[str, str]:
        """Fetch and save a URL as a research reference.  ADR-010."""
        payload: dict = {"url": url}
        if name:
            payload["name"] = name
        response = self.client.post("/ingest-url", json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def session_end(
        self,
        summary: str,
        decisions: list[str] | None = None,
        blockers: list[str] | None = None,
        project: str | None = None,
        source: str | None = None,
        harness: str | None = None,
        cwd: str | None = None,
        model: str | None = None,
        trigger: str | None = None,
        session_id: str | None = None,
        duration_seconds: int | None = None,
        push: bool | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Capture session outcomes via the API. ADR-010 (the project-slug derivation work
fields, the session-end hook audit push)."""
        # `is not None`, not truthiness. An empty list means "considered, none
        # to report"; eliding it makes the server read a parameter the caller
        # did send as one that never arrived, which is the signature its
        # envelope guard treats as a corrupted call. This method is where that
        # was first worked out; the operation spec is where it now lives, so
        # `save` above and MCP get it too instead of re-deriving it per-param.
        payload: dict = build_payload(
            SESSION_END_SPEC.params,
            {
                "summary": summary,
                "decisions": None if decisions is None else list(decisions),
                "blockers": None if blockers is None else list(blockers),
                "project": project,
                "source": source,
                "harness": harness,
                "cwd": cwd,
                "model": model,
                "trigger": trigger,
                "session_id": session_id,
                "duration_seconds": duration_seconds,
                "push": push,
                "dry_run": dry_run,
            },
        )
        response = self.client.post("/session-end", json=payload, timeout=SESSION_END_TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()

    def get_diff(self, days: int = 7, paths: str = None) -> dict[str, Any]:
        params: dict = {"days": days}
        if paths:
            params["paths"] = paths

        response = self.client.get("/diff", params=params)
        response.raise_for_status()
        return response.json()

    def consolidate(
        self,
        dry_run: bool = False,
        nightly: bool = False,
        sources: list[str] | None = None,
        respect_gate: bool = False,
    ) -> dict[str, Any]:
        body: dict = {
            "dry_run": dry_run,
            "nightly": nightly,
            "respect_gate": respect_gate,
        }
        # Omitted rather than sent as null so the server's default stays the
        # single definition of "which corpus".
        if sources:
            body["sources"] = list(sources)
        # Resolved from the module global at call time so an override reaches
        # both the request and the budget the CLI names in its timeout message.
        response = self.client.post(
            "/consolidate", json=body, timeout=CONSOLIDATION_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json()

    def archive(
        self,
        file_path: str,
        reason: str | None = None,
        superseded_by: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        payload: dict = {"file_path": file_path}
        if reason is not None:
            payload["reason"] = reason
        if superseded_by is not None:
            payload["superseded_by"] = superseded_by
        if dry_run:
            payload["dry_run"] = True
        # No model call, but a single archive writes the memory, appends to its
        # history sibling, flags dependents, updates the chunk index and commits
        # — enough work on a large store to outrun the 30 s default.
        response = self.client.post("/archive", json=payload, timeout=120.0)
        response.raise_for_status()
        return response.json()

    def restore(
        self, file_path: str, reason: str | None = None, dry_run: bool = False
    ):
        payload: dict = {"file_path": file_path}
        if reason is not None:
            payload["reason"] = reason
        if dry_run:
            payload["dry_run"] = True
        response = self.client.post("/restore", json=payload)
        response.raise_for_status()
        return response.json()

    def unretract(
        self,
        file_path: str,
        pref: str,
        reason: str | None = None,
        dry_run: bool = False,
    ):
        payload: dict = {"file_path": file_path, "pref": pref}
        if reason is not None:
            payload["reason"] = reason
        if dry_run:
            payload["dry_run"] = True
        response = self.client.post("/unretract", json=payload)
        response.raise_for_status()
        return response.json()

    def forget_withdraw(
        self, file_path: str, reason: str | None = None, dry_run: bool = False
    ):
        payload: dict = {"file_path": file_path}
        if reason is not None:
            payload["reason"] = reason
        if dry_run:
            payload["dry_run"] = True
        response = self.client.post(
            "/forget-withdraw", json=payload, timeout=120.0
        )
        response.raise_for_status()
        return response.json()

    def aliases_list(self) -> dict[str, Any]:
        response = self.client.get("/aliases")
        response.raise_for_status()
        return response.json()

    def aliases_check(self) -> dict[str, Any]:
        response = self.client.get("/aliases/check")
        response.raise_for_status()
        return response.json()

    def aliases_add(
        self,
        canonical: str,
        members: list[str],
        move: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        payload = {"canonical": canonical, "members": members, "move": move, "dry_run": dry_run}
        response = self.client.post("/aliases/add", json=payload)
        response.raise_for_status()
        return response.json()

    def aliases_remove(self, member: str, dry_run: bool = False) -> dict[str, Any]:
        payload = {"member": member, "dry_run": dry_run}
        response = self.client.post("/aliases/remove", json=payload)
        response.raise_for_status()
        return response.json()

    def handoff_export(
        self,
        project: str,
        types: list[str] | None = None,
        paths: list[str] | None = None,
        include: list[str] | None = None,
        since: str | None = None,
        expect_digest: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"project": project}
        for key, value in (("types", types), ("paths", paths), ("include", include),
                           ("since", since), ("expect_digest", expect_digest)):
            if value:
                payload[key] = value
        # A whole-store walk plus one read per record: give it the sweep budget
        # rather than the 30 s default on a large store.
        response = self.client.post("/handoff/export", json=payload, timeout=120.0)
        response.raise_for_status()
        return response.json()

    def handoff_import(
        self,
        bundle: dict[str, Any],
        project: str | None = None,
        expect_digest: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"bundle": bundle}
        if project:
            payload["project"] = project
        route = "/handoff/import"
        if expect_digest:
            payload["expect_digest"] = expect_digest
            route = "/handoff/import/apply"
        # Same sweep budget as export: the plan walks the recipient's store.
        response = self.client.post(route, json=payload, timeout=120.0)
        response.raise_for_status()
        return response.json()

    def project_init(self, slug: str) -> dict[str, Any]:
        """Create a project's record and status layer; existing files are left alone."""
        payload = build_payload(PROJECT_INIT_SPEC.params, {"slug": slug})
        # The record goes through the save path, embedding included: save's budget.
        response = self.client.post(
            PROJECT_INIT_SPEC.endpoint, json=payload, timeout=SAVE_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json()

    def archive_expired(self, dry_run: bool = False) -> dict[str, Any]:
        response = self.client.post("/archive-expired", json={"dry_run": dry_run})
        response.raise_for_status()
        return response.json()

    def trigger_add(
        self,
        description: str,
        memory_file: str,
        threshold: float | None = None,
        cooldown_hours: int | None = None,
        trigger_id: str | None = None,
        expires_at: str | None = None,
        authority: str | None = None,
        phrasings: list[str] | None = None,
    ) -> dict[str, Any]:
        # ADR-010: forward all four canonical params. Defaults live
        # in palinode.core.defaults so the CLI can show them in --help.  We
        # only include them in the body when non-None so the API still
        # receives explicit user intent vs implicit defaults.
        payload: dict = {
            "description": description,
            "memory_file": memory_file,
        }
        if phrasings is not None:
            payload["phrasings"] = phrasings
        if threshold is not None:
            payload["threshold"] = threshold
        if cooldown_hours is not None:
            payload["cooldown_hours"] = cooldown_hours
        if trigger_id is not None:
            payload["trigger_id"] = trigger_id
        if expires_at is not None:
            payload["expires_at"] = expires_at
        if authority is not None:
            payload["authority"] = authority
        response = self.client.post("/triggers", json=payload)
        response.raise_for_status()
        return response.json()

    def trigger_list(self) -> list[dict[str, Any]]:
        response = self.client.get("/triggers")
        response.raise_for_status()
        return response.json()

    def trigger_remove(self, trigger_id: str) -> dict[str, str]:
        response = self.client.delete(f"/triggers/{trigger_id}")
        response.raise_for_status()
        return response.json()

    def reindex(self) -> dict[str, Any]:
        response = self.client.post("/reindex", timeout=600.0)
        response.raise_for_status()
        return response.json()

    def rebuild_fts(self) -> dict[str, Any]:
        response = self.client.post("/rebuild-fts", timeout=60.0)
        response.raise_for_status()
        return response.json()

    def split_layers(self) -> dict[str, Any]:
        response = self.client.post("/split-layers", timeout=120.0)
        response.raise_for_status()
        return response.json()

    def bootstrap_ids(self) -> dict[str, Any]:
        response = self.client.post(
            "/bootstrap-fact-ids", timeout=STORE_SWEEP_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json()

    def bootstrap_ids_file(self, file_path: str) -> dict[str, Any]:
        """Tag one memory file (``palinode bootstrap-ids --file <rel-path>``)."""
        response = self.client.post(
            "/bootstrap-fact-ids", json={"file": file_path}, timeout=120.0
        )
        response.raise_for_status()
        return response.json()

    def get_history(self, file_path: str, limit: int = 20, detail: str = "summary") -> dict[str, Any]:
        params: dict = {"limit": limit, "detail": detail}
        response = self.client.get(f"/history/{file_path}", params=params, timeout=10.0)
        response.raise_for_status()
        return response.json()

    def get_entities(self, entity: str = None) -> list[dict[str, Any]] | dict[str, Any]:
        if entity:
            response = self.client.get(f"/entities/{entity}", timeout=10.0)
        else:
            response = self.client.get("/entities", timeout=10.0)
        response.raise_for_status()
        return response.json()

    def context_prime(self, cwd: str = None, project: str = None) -> dict[str, Any]:
        payload: dict = {}
        if cwd:
            payload["cwd"] = cwd
        if project:
            payload["project"] = project
        response = self.client.post("/context/prime", json=payload, timeout=15.0)
        response.raise_for_status()
        return response.json()

    def blame(self, file_path: str, search: str = None, claims: bool = False, sessions: bool = False) -> dict[str, Any]:
        params: dict = {}
        if search:
            params["search"] = search
        if claims:
            params["claims"] = "true"
        if sessions:
            params["sessions"] = "true"
        response = self.client.get(f"/blame/{file_path}", params=params, timeout=10.0)
        response.raise_for_status()
        return response.json()

    def trace(self, file_path: str) -> dict[str, Any]:
        response = self.client.get(f"/trace/{file_path}", timeout=15.0)
        response.raise_for_status()
        return response.json()

    def explain(
        self,
        bundle_id: str,
        *,
        view: str = "public",
        limit: int | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Explain one delivery by its receipt reference (``bundle_id``)."""
        params: dict[str, Any] = {"view": view}
        if limit is not None:
            params["limit"] = limit
        if session_id:
            params["session_id"] = session_id
        response = self.client.get(f"/explain/{bundle_id}", params=params, timeout=30.0)
        response.raise_for_status()
        return response.json()

    def rollback(
        self,
        file_path: str,
        commit: str = None,
        dry_run: bool = True,
        undo_retirements: bool = False,
    ) -> dict[str, Any]:
        params: dict = {
            "file_path": file_path,
            "dry_run": dry_run,
            "undo_retirements": undo_retirements,
        }
        if commit:
            params["commit"] = commit
        response = self.client.post("/rollback", params=params, timeout=30.0)
        response.raise_for_status()
        return response.json()

    def push(self) -> dict[str, Any]:
        response = self.client.post("/push", timeout=60.0)
        response.raise_for_status()
        return response.json()

    def dedup_suggest(
        self,
        content: str,
        min_similarity: float | None = None,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Find existing files semantically near draft content.

        Defaults applied server-side.  Returns the same shape as
        ``POST /dedup-suggest``: a list of ``{file_path, similarity, snippet,
        strong_dup}`` dicts ranked by descending similarity.
        """
        payload: dict = {"content": content}
        if min_similarity is not None:
            payload["min_similarity"] = min_similarity
        if top_k is not None:
            payload["top_k"] = top_k
        response = self.client.post("/dedup-suggest", json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def orphan_repair(
        self,
        broken_link: str,
        min_similarity: float | None = None,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Find files semantically near a broken `[[wikilink]]` target."""
        payload: dict = {"broken_link": broken_link}
        if min_similarity is not None:
            payload["min_similarity"] = min_similarity
        if top_k is not None:
            payload["top_k"] = top_k
        response = self.client.post("/orphan-repair", json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def cluster_neighbors(
        self,
        file_path: str,
        min_similarity: float | None = None,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Find semantically related files not already linked to/from file_path."""
        payload: dict = {"file_path": file_path}
        if min_similarity is not None:
            payload["min_similarity"] = min_similarity
        if top_k is not None:
            payload["top_k"] = top_k
        response = self.client.post("/cluster-neighbors", json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def topic_coverage(
        self,
        query: str,
        min_similarity: float | None = None,
    ) -> dict[str, Any]:
        """Check whether any wiki page already covers a topic phrase."""
        payload: dict = {"query": query}
        if min_similarity is not None:
            payload["min_similarity"] = min_similarity
        response = self.client.post("/topic-coverage", json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    def depends(self, slug: str) -> dict:
        """Return the dependency neighbourhood for *slug*."""
        response = self.client.get(f"/depends/{slug}", timeout=10.0)
        response.raise_for_status()
        return response.json()

    def depends_unblocked(self) -> list:
        """Return all slugs whose every depends_on is done."""
        response = self.client.get("/depends/_unblocked", timeout=10.0)
        response.raise_for_status()
        return response.json()

api_client = PalinodeAPI()
