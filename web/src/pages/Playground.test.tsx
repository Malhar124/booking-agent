import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ChangeEvent } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Playground } from "./Playground";

vi.mock("@/components/SchemaEditor", () => ({
  default: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <textarea
      aria-label="Schema (JSON)"
      value={value}
      onChange={(e: ChangeEvent<HTMLTextAreaElement>) => onChange(e.target.value)}
    />
  ),
}));

function sse(events: [string, unknown][]): Response {
  const text = events.map(([e, d]) => `event: ${e}\r\ndata: ${JSON.stringify(d)}\r\n\r\n`).join("");
  const body = new ReadableStream({
    start(c) {
      c.enqueue(new TextEncoder().encode(text));
      c.close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

const VOCAB = 263;
const done = {
  output: { label: "pos" },
  path: "local",
  valid: true,
  similarity: null,
  latency_ms: 812.4,
  ttft_ms: 120.2,
  tokens: 2,
  fallback_reason: "cloud_503",
  failover_ms: 41.5,
};

afterEach(() => vi.unstubAllGlobals());

describe("Playground", () => {
  it("streams a failover to the local path and shows the validated output", async () => {
    const fetch = vi.fn().mockResolvedValue(
      sse([
        ["path", { path: "local", reason: "cloud_503" }],
        ["token", { text: '{"label":"', allowed: 1, vocab: VOCAB, mask_ms: 0.1 }],
        ["token", { text: 'pos"}', allowed: 2, vocab: VOCAB, mask_ms: 0.2 }],
        ["done", done],
      ]),
    );
    vi.stubGlobal("fetch", fetch);
    render(<Playground />);
    await userEvent.click(await screen.findByRole("button", { name: "Generate" }));

    expect(await screen.findByText("Valid against the schema")).toBeInTheDocument();
    expect(screen.getByText("LOCAL")).toBeInTheDocument();
    expect(screen.getByText(/the cloud returned 503/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Token \d of 2/ })).toHaveLength(2);
    const [url, init] = fetch.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/v1/generate/stream");
    expect(JSON.parse(String(init.body)).options).toMatchObject({ force_path: null, use_cache: true });
    // The end of the stream must not turn a finished answer into an error.
    expect(screen.getByRole("button", { name: "Generate" })).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("blocks Generate while the schema is not valid JSON", async () => {
    render(<Playground />);
    const editor = await screen.findByLabelText("Schema (JSON)");
    await userEvent.clear(editor);
    await userEvent.type(editor, "not json");
    expect(screen.getByRole("button", { name: "Generate" })).toBeDisabled();
    expect(screen.getByText(/The schema is not valid JSON/)).toBeInTheDocument();
  });

  it("shows the gateway error when no path can answer", async () => {
    const error = { code: "overloaded", message: "the local queue is full; retry later", status: 429 };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse([
          ["path", { path: "local", reason: "cloud_503" }],
          ["error", error],
        ]),
      ),
    );
    render(<Playground />);
    await userEvent.click(await screen.findByRole("button", { name: "Generate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("the local queue is full; retry later");
  });
});
