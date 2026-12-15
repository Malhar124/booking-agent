import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { GrammarView, aperture } from "./GrammarView";

const VOCAB = 151_665;
const tokens = [
  { text: '{"', allowed: 1, vocab: VOCAB, mask_ms: 0.08 },
  { text: "item", allowed: 3421, vocab: VOCAB, mask_ms: 0.12 },
  { text: " shirt", allowed: VOCAB, vocab: VOCAB, mask_ms: 0.3 },
];

describe("GrammarView", () => {
  it("draws one labelled step per token and follows the newest one", () => {
    render(<GrammarView tokens={tokens} path="local" running={false} />);
    expect(screen.getAllByRole("button")).toHaveLength(3);
    expect(screen.getByRole("button", { name: /Token 2 of 3: "item"\. 3,421 of 151,665/ })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent('Token 3 of 3: " shirt". 151,665 of 151,665');
  });

  it("uses the singular after the first streamed token", () => {
    render(<GrammarView tokens={tokens.slice(0, 1)} path="local" running />);
    expect(screen.getByText(/^1 token\. Median/)).toBeInTheDocument();
  });

  it("explains a forced step when the user picks it", async () => {
    render(<GrammarView tokens={tokens} path="local" running={false} />);
    await userEvent.click(screen.getByRole("button", { name: /Token 1 of 3/ }));
    expect(screen.getByRole("status")).toHaveTextContent("Forced: only one token fits the grammar here.");
  });

  it("says why there is no mask when the cloud answered", () => {
    render(<GrammarView tokens={[]} path="cloud" running={false} />);
    expect(screen.getByText(/The cloud answered, so no grammar mask ran/)).toBeInTheDocument();
  });

  it("scales the bar by log share of the vocabulary", () => {
    expect(aperture(1, VOCAB)).toBe(0);
    expect(aperture(VOCAB, VOCAB)).toBe(1);
    expect(aperture(100, 10_000)).toBeCloseTo(0.5);
  });
});
