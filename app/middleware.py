"""Request logging: one line per request with an id, method, path, status and duration."""
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

logger = logging.getLogger("app.access")

# Accept a request id from a trusted proxy (Nginx will send X-Request-ID later) only if it
# is short and boring, so a client can't inject newlines or huge strings into our logs.
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


async def request_logging_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Unhandled error: log it as a 500, then let FastAPI's normal handling continue.
        logger.exception("id=%s %s %s -> 500 (unhandled)", request_id, request.method, request.url.path)
        raise
    duration_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = request_id
    # Only the path is logged, never the query string or body (may hold tokens/passwords).
    logger.info(
        "id=%s %s %s -> %d %.1fms",
        request_id, request.method, request.url.path, response.status_code, duration_ms,
    )
    return response
