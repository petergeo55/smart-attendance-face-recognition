"""Weak ETags for the read endpoints that boards and devices poll.

The body is serialized once and hashed; if the client already holds that version
(If-None-Match), the answer is an empty 304 instead of the same JSON again.
"""

import hashlib
from functools import lru_cache
from typing import Any

from fastapi import Request, Response
from pydantic import TypeAdapter


@lru_cache(maxsize=None)
def _adapter(model: Any) -> TypeAdapter:
    return TypeAdapter(model)


def _matches(if_none_match: str | None, etag: str) -> bool:
    """Weak comparison (RFC 9110): W/"x" and "x" match; a list or "*" is accepted too."""
    if not if_none_match:
        return False
    opaque = etag.removeprefix("W/")
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate == "*" or candidate.removeprefix("W/") == opaque:
            return True
    return False


def etag_json(request: Request, content: Any, model: Any) -> Response:
    """Serialize `content` as `model` (same JSON FastAPI would send) with a weak ETag."""
    adapter = _adapter(model)
    body = adapter.dump_json(adapter.validate_python(content, from_attributes=True))
    etag = f'W/"{hashlib.blake2b(body, digest_size=16).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)
