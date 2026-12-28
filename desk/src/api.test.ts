import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi, isSafe, parseSSE } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("parseSSE", () => {
  it("splits sse-starlette frames, which end lines with CRLF", () => {
    const { events, rest } = parseSSE('event: path\r\ndata: {"path":"local"}\r\n\r\nevent: tok');
    expect(events).toEqual([{ event: "path", data: '{"path":"local"}' }]);
    expect(rest).toBe("event: tok");
  });

  it("waits for the LF when a chunk ends between CR and LF", () => {
    const first = parseSSE("event: done\r\ndata: {}\r\n\r");
    expect(first.events).toEqual([]);
    const second = parseSSE(first.rest + "\n");
    expect(second.events).toEqual([{ event: "done", data: "{}" }]);
  });

  it("skips comment pings and joins multi-line data", () => {
    const { events } = parseSSE(": ping\r\n\r\ndata: a\ndata: b\n\n");
    expect(events).toEqual([{ event: "message", data: "a\nb" }]);
  });
});

describe("an error of the server", () => {
  it("has words for the user when the host answers in place of the app", async () => {
    vi.stubGlobal("fetch", async () => new Response("FUNCTION_INVOCATION_FAILED", { status: 500 }));
    await expect(agentApi.health()).rejects.toThrow("BookingDesk does not work at the moment.");
  });
});

describe("isSafe", () => {
  it("lets only https links leave the page", () => {
    expect(
      ["https://www.aviasales.com/x", "http://x.example/", "javascript:alert(1)", "//x.example"].map(isSafe),
    ).toEqual([true, false, false, false]);
  });
});
