"""Log in with Google. A small Google answers here: one code, and an ID token for one nonce."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
import structlog
from pydantic import ValidationError

from agent.api import AgentSettings
from agent.tests.fixtures import rows
from agent.tests.test_trips import FLIGHT, desk, run

ID, SECRET = "123-abc.apps.googleusercontent.com", "GOCSPX-very-secret"
GOOGLE = {"login": "google", "google_client_id": ID, "google_client_secret": SECRET}
START, DONE = "/v1/agent/login/google", "/v1/agent/login/google/done"
FAILED = "/#login-failed"


class Google:
    """`claims` and `answer` change what it says."""

    def __init__(self):
        self.nonce, self.claims, self.answer, self.asked = "", {}, None, []

    def __call__(self, request):
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        self.asked.append(dict(parse_qsl(request.content.decode())))
        if self.answer:
            return self.answer()
        claims = {
            "iss": "https://accounts.google.com",
            "aud": ID,
            "sub": "1",
            "exp": int(time.time()) + 3600,
            "nonce": self.nonce,
            "email": "ann@example.com",
            "email_verified": True,
        }
        body = json.dumps(claims | self.claims).encode()
        token = f"e30.{base64.urlsafe_b64encode(body).decode().rstrip('=')}.c2ln"
        return httpx.Response(200, json={"id_token": token, "access_token": "at-secret"})


@pytest.fixture
def google():
    return Google()


@pytest.fixture
def client(tmp_path, google):
    with desk(tmp_path, google=httpx.MockTransport(google), **GOOGLE) as c:
        c.follow_redirects = False
        yield c


def challenge(verifier: str) -> str:
    """RFC 7636, S256."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode()[:-1]


def begin(client, google) -> str:
    """Press the key. The state that Google gives back."""
    r = client.get(START)
    assert r.status_code == 303
    asked = parse_qs(urlsplit(r.headers["location"]).query)
    google.nonce, google.challenge = asked["nonce"][0], asked["code_challenge"][0]
    return asked["state"][0]


def finish(client, state, **more):
    return client.get(DONE, params={"state": state, "code": "4/one-code"} | more)


def log_in(client, google, **claims) -> dict[str, str]:
    """The header of a browser that is logged in. The client itself stays logged out."""
    google.claims = claims
    r = finish(client, begin(client, google))
    assert (r.status_code, r.headers["location"]) == (303, "/")
    key = next(c for c in r.headers.get_list("set-cookie") if c.startswith("desk="))
    client.cookies.clear()
    return {"Cookie": key.split(";")[0]}


def test_the_key_goes_to_google_and_asks_for_the_address_only(client):
    r = client.get(START)
    url = urlsplit(r.headers["location"])
    assert (
        f"{url.scheme}://{url.netloc}{url.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    )
    asked = dict(parse_qsl(url.query))
    state, nonce, wanted = asked.pop("state"), asked.pop("nonce"), asked.pop("code_challenge")
    assert asked == {
        "client_id": ID,
        "response_type": "code",
        "scope": "openid email",
        "redirect_uri": f"http://localhost:5174{DONE}",
        "prompt": "select_account",
        "code_challenge_method": "S256",
    }
    assert len(wanted) == 43 and len(state) == 43 and nonce and nonce != state
    assert SECRET not in r.headers["location"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and f"path={START}" in cookie
    # Who sees the address of the login cannot use its code: the proof is only in the cookie
    proof = r.cookies["desk-google"]
    assert challenge(proof) == wanted and proof not in r.headers["location"]
    assert client.get("/healthz").json()["login_url"] == f"http://localhost:5174{START}"


def test_the_login_gives_an_account_and_a_hidden_cookie(client, google):
    r = finish(client, begin(client, google))
    assert (r.status_code, r.headers["location"]) == (303, "/")
    desk_cookie, short = sorted(r.headers.get_list("set-cookie"), key=lambda c: "desk=" not in c)
    assert "HttpOnly" in desk_cookie and "samesite=strict" in desk_cookie.lower()
    assert "Max-Age=0" in short  # the state is used
    assert challenge(google.asked[0].pop("code_verifier")) == google.challenge
    assert google.asked == [
        {
            "code": "4/one-code",
            "client_id": ID,
            "client_secret": SECRET,
            "redirect_uri": f"http://localhost:5174{DONE}",
            "grant_type": "authorization_code",
        }
    ]
    assert client.get("/v1/agent/me").json() == {"email": "ann@example.com"}


def test_the_number_at_google_is_the_person_and_not_the_address(client, google, tmp_path):
    ann = log_in(client, google, sub="1")
    tid = run(client, FLIGHT, headers=ann)[0]["trip_id"]
    # Ann has a new address, and her old address belongs to another person now
    moved = log_in(client, google, sub="1", email="Ann.New@example.com")
    other = log_in(client, google, sub="2", email="ann@example.com")
    assert client.get("/v1/agent/me", headers=moved).json() == {"email": "ann.new@example.com"}
    assert client.get(f"/v1/agent/trips/{tid}", headers=moved).status_code == 200
    assert client.get(f"/v1/agent/trips/{tid}", headers=other).status_code == 404
    assert client.get("/v1/agent/trips", headers=other).json()["trips"] == []
    assert len(rows(tmp_path, "SELECT id FROM users")) == 2
    assert client.delete("/v1/agent/me", headers=moved).status_code == 204
    assert rows(tmp_path, "SELECT email FROM users") == [("ann@example.com",)]


def refused(client, r, tmp_path):
    assert (r.status_code, r.headers["location"]) == (303, FAILED)
    assert not any(c.startswith("desk=") for c in r.headers.get_list("set-cookie"))
    assert rows(tmp_path, "SELECT * FROM users") == rows(tmp_path, "SELECT * FROM browsers") == []


def test_an_answer_for_another_browser_is_refused(client, google, tmp_path):
    """Else a link from somebody could log a person in to the account of that somebody."""
    state = begin(client, google)
    client.cookies.clear()
    refused(client, finish(client, state), tmp_path)  # no cookie
    begin(client, google)
    for wrong in (state, "", "é"):
        refused(client, finish(client, wrong), tmp_path)
    assert google.asked == []  # nobody asked Google


def test_a_state_works_once(client, google, tmp_path):
    state = begin(client, google)
    assert finish(client, state).headers["location"] == "/"
    assert finish(client, state).headers["location"] == FAILED
    assert len(google.asked) == 1


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "of another login"},
        {"aud": "other.apps.googleusercontent.com"},
        {"aud": [ID, "other"]},
        {"iss": "https://accounts.example.com"},
        {"exp": 1_600_000_000},
        {"email_verified": False},
        {"email_verified": "false"},
        {"email": "no address"},
        {"email": None},
        {"sub": ""},
        {"sub": None},
    ],
)
def test_a_wrong_id_token_is_refused(client, google, tmp_path, claims):
    google.claims = claims
    refused(client, finish(client, begin(client, google)), tmp_path)


def no_network():
    raise httpx.ConnectTimeout("no network")


@pytest.mark.parametrize(
    "answer",
    [
        lambda: httpx.Response(400, json={"error": "invalid_grant"}),
        lambda: httpx.Response(200, text="<html>"),
        lambda: httpx.Response(200, json=[]),
        lambda: httpx.Response(200, json={}),
        lambda: httpx.Response(200, json={"id_token": "x"}),
        lambda: httpx.Response(200, json={"id_token": "a.b.c"}),
        lambda: httpx.Response(200, json={"id_token": "e30.W10.c2ln"}),
        lambda: httpx.Response(302, headers={"location": "https://example.com"}),
        no_network,
    ],
)
def test_a_google_that_does_not_work_is_no_login(client, google, tmp_path, answer):
    google.answer = answer
    refused(client, finish(client, begin(client, google)), tmp_path)


def test_a_person_who_says_no_at_google_comes_back_to_the_page(client, google, tmp_path):
    state = begin(client, google)
    r = client.get(DONE, params={"state": state, "error": "access_denied"})
    refused(client, r, tmp_path)
    assert google.asked == []


def test_the_log_has_the_reason_and_nothing_secret(client, google):
    google.answer = lambda: httpx.Response(401, json={"error": "invalid_client"})
    with structlog.testing.capture_logs() as logs:
        finish(client, begin(client, google))
        google.answer, google.claims = None, {"email_verified": False}
        finish(client, begin(client, google))
    text = str(logs)
    assert "invalid_client" in text and len(logs) == 2
    for private in (SECRET, "one-code", "ann@example.com", "at-secret", google.nonce):
        assert private not in text


def test_one_network_cannot_make_the_app_ask_google_all_day(tmp_path, google, monkeypatch):
    monkeypatch.setattr("agent.accounts.LOGINS_FROM", 2)
    here = {"x-forwarded-for": "203.0.113.7"}
    transport = httpx.MockTransport(google)
    with desk(tmp_path, google=transport, address_header="x-forwarded-for", **GOOGLE) as client:
        client.follow_redirects = False
        client.headers.update(here)
        ends = [finish(client, begin(client, google)).headers["location"] for _ in range(3)]
    assert ends == ["/", "/", FAILED] and len(google.asked) == 2


def test_only_the_chosen_login_is_open(client, tmp_path):
    """A login link would go to the log of a public server."""
    assert client.post("/v1/agent/login", json={"email": "ann@example.com"}).status_code == 404
    assert client.post("/v1/agent/login/confirm", json={"token": "x" * 43}).status_code == 404
    for settings in ({}, {"login": "email"}):
        folder = tmp_path / str(len(settings))
        folder.mkdir()
        with desk(folder, **settings) as other:
            assert other.get(START).status_code == other.get(DONE).status_code == 404
            assert other.get("/healthz").json()["login_url"] == ""


def test_on_a_public_address_the_cookies_need_https(tmp_path, google):
    public = {"public_url": "https://desk.example.com/"}
    with desk(tmp_path, google=httpx.MockTransport(google), **GOOGLE, **public) as client:
        client.follow_redirects = False
        r = client.get(START)
        assert "; secure" in r.headers["set-cookie"].lower()
        back = parse_qs(urlsplit(r.headers["location"]).query)["redirect_uri"]
        assert back == [f"https://desk.example.com{DONE}"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"google_client_id": ""},
        {"google_client_secret": ""},
        {"google_client_id": SECRET},  # the two in the wrong place
        {"public_url": "http://desk.example.com"},  # Google refuses it, and so do we
        {"user_header": "x-desk-user"},
        {"planner": "classic"},
    ],
)
def test_a_login_that_cannot_work_stops_the_start(wrong):
    with pytest.raises(ValidationError) as e:
        AgentSettings(_env_file=None, database_url="postgresql://u:pw-secret@h/d", **GOOGLE | wrong)
    assert SECRET not in str(e.value) and "pw-secret" not in str(e.value)  # it goes to the log
