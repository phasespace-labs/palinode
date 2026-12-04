"""Project records.

  POST /project/init   create projects/<slug>.md and projects/<slug>-status.md

The capability is :func:`palinode.core.project_record.init_project`; what stays
here is the transport: rate limiting, the source header, and mapping a refusal
onto HTTP 400.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from palinode.api.memory_write import _resolve_source
from palinode.api.rate_limit import _RATE_LIMIT_WRITE, _check_rate_limit
from palinode.core.path_guard import PathTraversalError
from palinode.core.project_record import ProjectInitError, init_project
from palinode.core.save import SaveValidationError

router = APIRouter()


class ProjectInitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Lowercase letters, digits and single hyphens; checked by the capability.
    slug: str


@router.post("/project/init")
def project_init_api(req: ProjectInitRequest, request: Request = None) -> dict[str, Any]:
    """Create a project's record and status layer; an existing file is left as it is."""
    if request:
        client_ip = request.client.host if request.client else "unknown"
        if not _check_rate_limit(client_ip, "write", _RATE_LIMIT_WRITE):
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
    try:
        return init_project(req.slug, source=_resolve_source(None, request))
    except (ProjectInitError, SaveValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except PathTraversalError:
        raise HTTPException(status_code=403, detail="Invalid path") from None
