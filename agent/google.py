"""Log in with Google: the OpenID Connect flow for a server that has a secret.

Rules: https://developers.google.com/identity/openid-connect/openid-connect
We ask for the email address only: no name, no photo, no access to mail or files.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Literal
from urllib.parse import urlencode

import httpx
import structlog
from pydantic import BaseModel, Field

from agent.accounts import EMAIL

log = structlog.get_logger()
PATH = "/v1/agent/login/google"
DONE = f"{PATH}/done"  # Google sends the browser here. The client at Google has this address too
COOKIE = "desk-google"  # the state, for the minutes that the user is at Google
MINUTES = 10
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"


class Answer(BaseModel):
    id_token: str = Field(pattern=r"^[\w-]+\.[\w-]+\.[\w-]+$")


class Person(BaseModel):
    """What the ID token says. `sub` is the person: an address can go to another person."""

    iss: Literal["https://accounts.google.com", "accounts.google.com"]
    aud: str
    sub: str = Field(min_length=1, max_length=255)
    exp: int
    nonce: str
    email: str = Field(max_length=254, pattern=EMAIL)
    email_verified: bool


def _nonce(state: str) -> str:
    """Ties the ID token to this browser too: a code of another login brings another nonce."""
    return hashlib.sha256(state.encode()).hexdigest()


def same(cookie: str, state: str) -> bool:
    return bool(cookie) and secrets.compare_digest(cookie.encode(), state.encode())


def address(client_id: str, back: str, state: str) -> str:
    """Where the browser goes. Google always asks which account, also after a log out here."""
    asked = {
        "client_id": client_id,
        "response_type": "code",
        "scope": "openid email",
        "redirect_uri": back,
        "state": state,
        "nonce": _nonce(state),
        "prompt": "select_account",
    }
    return f"{AUTH}?{urlencode(asked)}"


async def person(
    code: str,
    state: str,
    client: tuple[str, str],
    back: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Person | None:
    """Who logged in. None: Google refused, or the ID token is not for this app and this browser.

    We do not check the signature: the token comes from Google itself over HTTPS, and Google says
    that this is enough. It is not enough for a token that a browser sends."""
    client_id, secret = client
    asked = {
        "code": code,
        "client_id": client_id,
        "client_secret": secret,
        "redirect_uri": back,
        "grant_type": "authorization_code",
    }
    try:
        async with httpx.AsyncClient(transport=transport, timeout=10) as http:
            r = await http.post(TOKEN, data=asked)
        if r.status_code != 200:  # its text names the fault, such as invalid_client
            log.warning("google_refused", status=r.status_code, answer=r.text[:200])
            return None
        claims = Answer.model_validate_json(r.content).id_token.split(".")[1]
        who = Person.model_validate_json(
            base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4))
        )
    except (httpx.HTTPError, ValueError) as e:  # only the kind: the text can have the token
        log.warning("google_failed", error=type(e).__name__)
        return None
    if (who.aud, who.nonce) != (client_id, _nonce(state)) or who.exp <= time.time():
        log.warning("google_token_not_for_us")
        return None
    if not who.email_verified:
        log.warning("google_address_not_verified")
        return None
    return who
