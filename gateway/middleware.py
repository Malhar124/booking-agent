"""What each HTTP program of this repository needs: known hosts only, logs with no secrets, and
one request ID that goes from the agent through the gateway to the worker."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence

import structlog
from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOCAL_HOSTS = ("localhost", "127.0.0.1")
ID_HEADER = "x-request-id"
ID = re.compile(r"[0-9A-Za-z_-]{1,64}")  # an ID from outside goes into the log


def install(app: FastAPI, allowed_hosts: Sequence[str] = LOCAL_HOSTS) -> None:
    # The default formatter prints the local variables of each frame when `rich` is installed.
    # In an HTTP call one of them is the header with the API key.
    renderer = structlog.dev.ConsoleRenderer.get_active()
    renderer.exception_formatter = structlog.dev.plain_traceback
    # The programs have no login and listen on this computer only. A web page could still reach
    # them when its own name points at 127.0.0.1 (DNS rebinding); its Host header shows that name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.add_middleware(RequestId)


def forward() -> dict[str, str]:
    """The header that gives this request's ID to the next program."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    return {ID_HEADER: request_id} if request_id else {}


class RequestId:
    """Puts the ID of the request (given or new) in each log line and in the response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = Headers(scope=scope).get(ID_HEADER, "")
        request_id = given if ID.fullmatch(given) else uuid.uuid4().hex

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[ID_HEADER] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            await self.app(scope, receive, send_with_id)
