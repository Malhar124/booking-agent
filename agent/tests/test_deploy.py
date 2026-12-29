"""The files that put BookingDesk on a public address, and the CI that checks them."""

import json
import re
import runpy
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.api import AgentSettings

ROOT = Path(__file__).parents[2]


def headers_of_vercel():
    (all_paths,) = json.loads((ROOT / "deploy/vercel/vercel.json").read_text())["headers"]
    assert all_paths["source"] == "/(.*)"
    return {h["key"]: h["value"] for h in all_paths["headers"]}


def test_the_browser_gets_strict_rules_from_both_web_servers():
    """The browser test (desk/e2e) runs with these headers, so a rule that is too strict fails."""
    sent = headers_of_vercel()
    policy = dict(part.split(" ", 1) for part in sent["Content-Security-Policy"].split("; "))
    assert policy == {
        "default-src": "'self'",
        "img-src": "'self' data:",
        "object-src": "'none'",
        "base-uri": "'none'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    assert sent["X-Content-Type-Options"] == "nosniff" and "Permissions-Policy" in sent
    caddy = (ROOT / "deploy/Caddyfile").read_text()
    for name in ("Content-Security-Policy", "Permissions-Policy", "Referrer-Policy"):
        assert re.search(rf'{name} "?{re.escape(sent[name])}"?\n', caddy), name


def test_ci_runs_fixed_actions_and_can_only_read():
    """A tag of an action can move to other code. A commit cannot."""
    for file in (ROOT / ".github/workflows").glob("*.yml"):
        text = file.read_text()
        used = re.findall(r"uses: (\S+)", text)
        assert used and [u for u in used if not re.search(r"@[0-9a-f]{40}$", u)] == [], file
        assert re.search(r"^permissions:\n  contents: read\n", text, re.M), file
        assert "pull_request_target" not in text, file


def test_a_public_address_does_not_start_without_a_login(monkeypatch, tmp_path):
    """With no login all visitors are the same user: each of them reads the trips of all."""
    for name in ("LOGIN", "USER_HEADER", "ALLOWED_HOSTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PGSSLROOTCERT", "")
    monkeypatch.chdir(tmp_path)  # no .env here
    with pytest.raises(ValidationError, match="LOGIN"):
        runpy.run_path(str(ROOT / "deploy/vercel/app.py"))
    AgentSettings(allowed_hosts=["desk.example.com"], user_header="x-desk-user")
    AgentSettings()  # this computer only
