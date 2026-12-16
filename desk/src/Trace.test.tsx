import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Trace, doing } from "./Trace";

describe("Trace", () => {
  it("opens and closes", async () => {
    render(<Trace steps={[{ type: "step", step: "book", confirmation: "BD-1EB625" }]} />);
    const summary = screen.getByText("How this answer was made");
    const details = summary.closest("details")!;
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    await userEvent.click(summary);
    expect(details).not.toHaveAttribute("open");
  });

  it("names the shown option that a typed booking took its values from", () => {
    const extract = {
      type: "step",
      step: "extract",
      values: { time: "7 pm" },
      dropped: {},
      option: "Il Forno",
    } as const;
    render(<Trace steps={[extract]} />);
    expect(screen.getByText("time: 7 pm. Other values from the shown option: Il Forno")).toBeInTheDocument();
  });

  it("tells a hand-off from a booking that waits for a confirm", () => {
    const steps = [
      { type: "step", step: "tool", intent: "ReserveHotel", handoff: "Bahia Resort Hotel" },
      { type: "step", step: "tool", intent: "ReserveHotel", handoff: null },
      { type: "step", step: "tool", intent: "SearchHotel", found: 0, note: "Live hotel prices are off." },
    ] as const;
    render(<Trace steps={[...steps]} />);
    expect(screen.getByText("gives the link to Bahia Resort Hotel")).toBeInTheDocument();
    expect(screen.getByText("no one shown option")).toBeInTheDocument();
    expect(screen.getByText("0 found. Live hotel prices are off.")).toBeInTheDocument();
  });

  it("names the missing slots in words", () => {
    render(<Trace steps={[{ type: "step", step: "tool", intent: "SearchHotel", missing: ["check_in_date"] }]} />);
    expect(screen.getByText("asks for check in date")).toBeInTheDocument();
  });

  it("says who chose the step, and who wrote an answer", () => {
    const plan = { type: "step", step: "plan", tool: null } as const;
    const { rerender } = render(<Trace steps={[{ ...plan, by: "gemma", tokens: 90 }]} />);
    expect(screen.getByText("The Gemini API wrote the answer")).toBeInTheDocument();
    rerender(<Trace steps={[{ ...plan, by: "rules", error: "unavailable" }]} />);
    expect(screen.getByText("Rules chose a fixed answer (Gemini API: unavailable)")).toBeInTheDocument();
    rerender(<Trace steps={[{ ...plan, by: "rules", error: "not needed", tool: "SearchHotel" }]} />);
    expect(screen.getByText("Rules chose SearchHotel")).toBeInTheDocument();
  });

  it("says what the agent does now from the last finished step", () => {
    expect(doing([])).toBe("Reading your message");
    expect(doing([{ type: "step", step: "extract" }])).toBe("Writing the answer"); // a search starts at once
    expect(doing([{ type: "step", step: "plan", tool: "SearchHotel" }])).toBe("Searching");
    expect(doing([{ type: "step", step: "plan", tool: null }])).toBe("Writing the answer");
  });
});
