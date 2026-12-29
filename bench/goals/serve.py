"""BookingDesk with the built page and recorded prices, for the browser test (desk/e2e). It uses no
network and no key, and has a new database for each run: python -m bench.goals.serve <port> [google]
Its answers have the headers of the public address: the browser refuses here what it refuses there.

With "google" each user logs in, and a stand-in for Google answers. The code that the test sends is
the ID token's content: {"nonce", "sub", "email"}."""

import base64
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import uvicorn
from fastapi import Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint

from agent.api import AgentSettings, create_app
from agent.travel import Travel
from bench.goals.world import TODAY, World

ROOT = Path(__file__).parents[2]
PAGE = ROOT / "desk" / "dist"
CLIENT = "test.apps.googleusercontent.com"


def google(request: httpx.Request) -> httpx.Response:
    said = json.loads(parse_qs(request.content.decode())["code"][0])
    same = {"iss": "https://accounts.google.com", "aud": CLIENT, "email_verified": True}
    claims = json.dumps(same | {"exp": int(time.time()) + 60} | said).encode()
    middle = base64.urlsafe_b64encode(claims).decode().rstrip("=")
    return httpx.Response(200, json={"id_token": f"e30.{middle}.c2ln"})


if __name__ == "__main__":
    travel = Travel("token", "key", World().transport, lambda: TODAY, currency="INR", region="in")
    file = Path(tempfile.mkdtemp()) / "agent.db"
    login: dict[str, Any] = {}
    if "google" in sys.argv:
        page = f"http://127.0.0.1:{sys.argv[1]}"
        login = {"login": "google", "google_client_id": CLIENT, "public_url": page}
        login["google_client_secret"] = "test"
    settings = AgentSettings(_env_file=None, agent_db_path=file, database_url="", **login)
    app = create_app(settings, travel=travel, google_http=httpx.MockTransport(google))
    (rule,) = json.loads((ROOT / "deploy/vercel/vercel.json").read_text())["headers"]

    @app.middleware("http")
    async def as_on_vercel(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.update({h["key"]: h["value"] for h in rule["headers"]})
        return response

    app.mount("/", StaticFiles(directory=PAGE, html=True))
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
