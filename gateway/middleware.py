"""What each HTTP program of this repository needs: known hosts only, no changes from another
website, bodies of a limited size, logs with no secrets, and one request ID that goes from the agent
through the gateway to the worker."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from urllib.parse import urlsplit

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOCAL_HOSTS = ("localhost", "127.0.0.1")
ID_HEADER = "x-request-id"
ID = re.compile(r"[0-9A-Za-z_-]{1,64}")  # an ID from outside goes into the log
MAX_BODY = 1_000_000  # bytes of one request: a prompt and its schema


def install(
    app: FastAPI, allowed_hosts: Sequence[str] = LOCAL_HOSTS, max_body: int = MAX_BODY
) -> None:
    app.max_body_size = max_body
    app.add_exception_handler(RequestValidationError, _invalid)
    # The default formatter prints the local variables of each frame when `rich` is installed.
    # In an HTTP call one of them is the header with the API key.
    renderer = structlog.dev.ConsoleRenderer.get_active()
    renderer.exception_formatter = structlog.dev.plain_traceback
    # The programs have no login and listen on this computer only. A web page could still reach
    # them when its own name points at 127.0.0.1 (DNS rebinding); its Host header shows that name.
    app.add_middleware(OwnPage)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.add_middleware(RequestId)


async def _invalid(_: Request, e: Exception) -> JSONResponse:
    """The first faults of a request, without its input: FastAPI sends all of it back."""
    assert isinstance(e, RequestValidationError)
    faults = [{k: fault[k] for k in ("type", "loc", "msg")} for fault in e.errors()[:5]]
    return JSONResponse({"detail": faults}, 422)


class OwnPage:
    """Refuses a change that the page of another website sends. The same rules as in Go:
    https://pkg.go.dev/net/http#CrossOriginProtection"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            headers = Headers(scope=scope)
            site, origin = headers.get("sec-fetch-site"), headers.get("origin")
            # A program that is no browser sends neither. It also has no cookie of somebody else.
            ours = origin is None or urlsplit(origin).netloc == headers.get("host")
            if site not in ("same-origin", "none") if site else not ours:
                structlog.get_logger().warning("refused", code="other_site")
                detail = {"code": "other_site", "message": "Another website sent this."}
                return await JSONResponse({"detail": detail}, 403)(scope, receive, send)
        await self.app(scope, receive, send)


def forward() -> dict[str, str]:
    """The header that gives this request's ID to the next program."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    return {ID_HEADER: request_id} if request_id else {}


class RequestId:
    """Puts the ID of the request (given or new) in each log line and in the response, and keeps
    the response out of each cache: it is for one person."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = Headers(scope=scope).get(ID_HEADER, "")
        request_id = given if ID.fullmatch(given) else uuid.uuid4().hex

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[ID_HEADER] = request_id
                headers.setdefault("cache-control", "no-store")
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            await self.app(scope, receive, send_with_id)
