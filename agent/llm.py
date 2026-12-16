"""The planner model on the Gemini API (`generateContent`), with the free tier's limits kept here.

Request format from Google's Gemma page (https://gemma.ai/deployment/gemini-api/):
`systemInstruction`, `contents`, `tools[].functionDeclarations` and `thinkingConfig.thinkingLevel`.
Tool results go back as plain text messages, so the client needs no `functionResponse` format.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

BASE = "https://generativelanguage.googleapis.com/v1beta"
OUTPUT_ALLOWANCE = 300  # tokens added to the prompt estimate for the answer


class LLMError(Exception):
    """One error type for every failure, so the agent can fall back to its rules."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason  # no_key | rate_limited | unavailable | rejected | bad_response


@dataclass(frozen=True)
class Tool:
    name: str
    description: str  # no parameters: code fills the arguments from the state


@dataclass(frozen=True)
class Reply:
    text: str
    tool: str | None
    tokens: int


class Limiter:
    """The free tier's three limits: requests and tokens per minute, requests per day."""

    def __init__(
        self, rpm: int, tpm: int, rpd: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.rpm, self.tpm, self.rpd, self.clock = rpm, tpm, rpd, clock
        self.calls: deque[list[float]] = deque()  # [time, tokens]

    def wait_s(self, tokens: int) -> float:
        """Seconds until a call of this size fits; infinity if it cannot fit today."""
        now = self.clock()
        # shortcut: a rolling 24 h window; Google resets at midnight Pacific, so this is stricter.
        while self.calls and self.calls[0][0] <= now - 86_400:
            self.calls.popleft()
        if len(self.calls) >= self.rpd or tokens > self.tpm:
            return math.inf
        minute = [c for c in self.calls if c[0] > now - 60]
        if len(minute) >= self.rpm or sum(t for _, t in minute) + tokens > self.tpm:
            return minute[0][0] + 60 - now
        return 0.0

    def record(self, tokens: int) -> list[float]:
        """Call it before the request, so that calls at the same time count each other. The
        caller sets the real number of tokens in the returned entry."""
        self.calls.append([self.clock(), tokens])
        return self.calls[-1]


class Gemma:
    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.1-flash-lite",
        base: str = BASE,
        transport: httpx.AsyncBaseTransport | None = None,
        limiter: Limiter | None = None,
        timeout_s: float = 5.0,  # for the whole call; after it the agent's rules pick the step
        max_wait_s: float = 0.0,  # chat fails fast; benchmarks may wait for the next slot
    ) -> None:
        self.api_key, self.model, self.base = api_key, model, base
        self.transport, self.timeout_s, self.max_wait_s = transport, timeout_s, max_wait_s
        self.limiter = limiter or Limiter(rpm=15, tpm=16_000, rpd=14_400)

    async def chat(self, system: str, messages: list[tuple[str, str]], tools: list[Tool]) -> Reply:
        """messages: (role, text) pairs, role "user" or "model"."""
        if not self.api_key:
            raise LLMError("no_key", "set GEMINI_API_KEY in .env")
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": role, "parts": [{"text": text}]} for role, text in messages],
            "generationConfig": {
                "temperature": 0.0,
                "thinkingConfig": {"thinkingLevel": "minimal"},
            },
        }
        if tools:
            decls = [{"name": t.name, "description": t.description} for t in tools]
            body["tools"] = [{"functionDeclarations": decls}]
        estimate = len(json.dumps(body)) // 4 + OUTPUT_ALLOWANCE
        while (wait := self.limiter.wait_s(estimate)) > 0:
            if wait > self.max_wait_s:
                raise LLMError("rate_limited", f"free-tier limit, next slot in {wait:.0f} s")
            await asyncio.sleep(wait)
        call = self.limiter.record(estimate)

        url = f"{self.base}/models/{self.model}:generateContent"
        try:
            async with (
                asyncio.timeout(self.timeout_s),
                httpx.AsyncClient(transport=self.transport, timeout=None) as http,
            ):
                r = await http.post(url, json=body, headers={"x-goog-api-key": self.api_key})
        except (httpx.TransportError, TimeoutError) as e:
            raise LLMError("unavailable", type(e).__name__) from e
        try:
            data = r.json()
        except ValueError:
            data = None
        usage = data.get("usageMetadata") if isinstance(data, dict) else None
        total = usage.get("totalTokenCount") if isinstance(usage, dict) else None
        tokens = total if isinstance(total, int) and total > 0 else estimate
        call[1] = tokens
        if r.status_code == 429:
            raise LLMError("rate_limited", "429 from the API")
        if r.status_code >= 500:
            raise LLMError("unavailable", f"{r.status_code} from the API")
        if r.status_code != 200:
            raise LLMError("rejected", f"{r.status_code}: {_message(data)}")
        text, tool = _parse(data, {t.name for t in tools})
        return Reply(text, tool, tokens)


def _message(data: Any) -> str:
    err = data.get("error") if isinstance(data, dict) else None
    return str(err.get("message", ""))[:200] if isinstance(err, dict) else ""


def _parse(data: Any, names: set[str]) -> tuple[str, str | None]:
    """The model's answer is untrusted: accept only a known tool name or non-empty text."""
    try:
        parts = [p for p in data["candidates"][0]["content"]["parts"] if isinstance(p, dict)]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError("bad_response", "no candidate in the answer") from e
    text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought")).strip()
    call = next((p["functionCall"] for p in parts if isinstance(p.get("functionCall"), dict)), None)
    if call is not None:
        if call.get("name") not in names:
            raise LLMError("bad_response", f"unknown tool {call.get('name')!r}")
        return text, str(call["name"])
    if not text:
        raise LLMError("bad_response", "empty answer")
    return text, None
