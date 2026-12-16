import asyncio
import json

import httpx
import pytest

from agent.llm import Gemma, Limiter, LLMError, Tool

TOOLS = [Tool("FindRestaurants", "Search restaurants"), Tool("ReserveRestaurant", "Book a table")]


def reply(*parts, usage=None):
    body = {"candidates": [{"content": {"role": "model", "parts": list(parts)}}]}
    if usage:
        body["usageMetadata"] = {"totalTokenCount": usage}
    return httpx.Response(200, json=body)


def client(handler, **kw) -> Gemma:
    return Gemma("test-key", transport=httpx.MockTransport(handler), **kw)


async def test_sends_the_documented_request_and_reads_a_function_call():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"] = str(request.url), request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return reply({"functionCall": {"name": "FindRestaurants", "args": {}}}, usage=321)

    out = await client(handler).chat("Be brief.", [("user", "Italian in San Jose")], TOOLS)
    assert (out.tool, out.text, out.tokens) == ("FindRestaurants", "", 321)
    assert seen["url"].endswith("/models/gemini-3.1-flash-lite:generateContent")
    assert seen["key"] == "test-key"
    body = seen["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "Italian in San Jose"}]}]
    assert [f["name"] for f in body["tools"][0]["functionDeclarations"]] == [t.name for t in TOOLS]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


async def test_reads_text_and_skips_thought_parts():
    out = await client(lambda _: reply({"text": "plan", "thought": True}, {"text": "Hi!"})).chat(
        "s", [("user", "hello")], TOOLS
    )
    assert (out.text, out.tool) == ("Hi!", None)
    assert out.tokens > 0  # estimated when the response has no usage data


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(429, json={}), "rate_limited"),
        (httpx.Response(503, json={}), "unavailable"),
        (httpx.Response(400, json={}), "rejected"),
        (reply({"functionCall": {"name": "DeleteEverything", "args": {}}}), "bad_response"),
        (reply(), "bad_response"),
        (httpx.Response(200, text="not json"), "bad_response"),
    ],
)
async def test_failures_raise_one_typed_error(response, reason):
    with pytest.raises(LLMError) as e:
        await client(lambda _: response).chat("s", [("user", "hi")], TOOLS)
    assert e.value.reason == reason


async def test_timeout_is_unavailable():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMError) as e:
        await client(handler).chat("s", [("user", "hi")], TOOLS)
    assert e.value.reason == "unavailable"


async def test_the_wait_has_one_limit_for_the_whole_call():
    async def handler(_):
        await asyncio.sleep(5)  # a mock transport ignores the limits of httpx for each step
        return reply({"text": "late"})

    gemma = client(handler, timeout_s=0.01)
    with pytest.raises(LLMError) as e:
        await asyncio.wait_for(gemma.chat("s", [("user", "hi")], TOOLS), 1)
    assert e.value.reason == "unavailable"
    assert len(gemma.limiter.calls) == 1  # Google counts a late call too


async def test_calls_at_the_same_time_stay_in_the_limit():
    sent = 0

    async def handler(_):
        nonlocal sent
        sent += 1
        await asyncio.sleep(0.01)
        return reply({"text": "Hi"}, usage=10)

    gemma = client(handler, limiter=Limiter(rpm=3, tpm=100_000, rpd=100))
    calls = [gemma.chat("s", [("user", "hi")], []) for _ in range(8)]
    answers = await asyncio.gather(*calls, return_exceptions=True)
    assert (
        sent == 3 and [a.reason for a in answers if isinstance(a, LLMError)] == ["rate_limited"] * 5
    )
    assert [tokens for _, tokens in gemma.limiter.calls] == [10] * 3  # what Google counted


@pytest.mark.parametrize("usage", [None, "many", {"totalTokenCount": "many"}, {}])
async def test_an_answer_with_odd_usage_data_is_still_an_answer(usage):
    body = {"candidates": [{"content": {"parts": [{"text": "Hi"}]}}], "usageMetadata": usage}
    gemma = client(lambda _: httpx.Response(200, json=body))
    out = await gemma.chat("s", [("user", "hi")], [])
    assert out.text == "Hi" and out.tokens > 0


async def test_no_key_fails_without_a_request():
    def handler(_):
        raise AssertionError("no request without a key")

    with pytest.raises(LLMError) as e:
        await Gemma("", transport=httpx.MockTransport(handler)).chat("s", [("user", "hi")], [])
    assert e.value.reason == "no_key"


async def test_a_full_limiter_fails_fast_instead_of_calling():
    limiter = Limiter(rpm=1, tpm=10_000, rpd=100)
    limiter.record(10)
    with pytest.raises(LLMError) as e:
        await client(lambda _: reply({"text": "x"}), limiter=limiter).chat(
            "s", [("user", "hi")], []
        )
    assert e.value.reason == "rate_limited"


def test_the_default_limit_is_the_free_tiers_15_requests_a_minute():
    lim = Gemma("k").limiter
    for _ in range(15):
        assert lim.wait_s(1) == 0
        lim.record(1)
    assert lim.wait_s(1) > 0


def test_limiter_counts_requests_tokens_and_days():
    now = [0.0]
    lim = Limiter(rpm=2, tpm=1_000, rpd=3, clock=lambda: now[0])
    assert lim.wait_s(100) == 0
    lim.record(900)
    assert lim.wait_s(200) == 60  # tokens per minute would go over
    assert lim.wait_s(100) == 0
    lim.record(50)
    assert lim.wait_s(1) == 60  # requests per minute
    now[0] = 61
    assert lim.wait_s(500) == 0
    lim.record(10)
    assert lim.wait_s(1) == float("inf")  # 3 per day used
