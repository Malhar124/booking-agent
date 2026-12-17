import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Trace, doing } from "./Trace";

describe("Trace", () => {
  it("opens and closes", async () => {
    render(<Trace steps={[{ type: "step", step: "route", domain: "hotel" }]} />);
    const summary = screen.getByText("How this answer was made");
    const details = summary.closest("details")!;
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    await userEvent.click(summary);
    expect(details).not.toHaveAttribute("open");
  });

  it("names the shown option that a message took its values from", () => {
    const extract = {
      type: "step",
      step: "extract",
      values: { number_of_rooms: "2" },
      dropped: {},
      option: "Bahia Resort Hotel",
    } as const;
    render(<Trace steps={[extract]} />);
    expect(
      screen.getByText("number of rooms: 2. Other values from the shown option: Bahia Resort Hotel"),
    ).toBeInTheDocument();
  });

  it("says which link it gives, and why there is none", () => {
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

  it("says what the user took back, what is not wanted, and what nobody checked", () => {
    const steps = [
      {
        type: "step",
        step: "extract",
        values: {},
        dropped: {},
        cleared: ["max_price"],
        avoid: { airlines: ["Delta"] },
      },
      { type: "step", step: "plan", by: "local model", tool: "SearchOnewayFlight", change: "without the airline" },
      { type: "step", step: "plan", by: "rules", tool: "SearchOnewayFlight", change: "on other days" },
      { type: "step", step: "tool", intent: "SearchOnewayFlight", found: 2, unchecked: ["refundable tickets"] },
    ] as const;
    render(<Trace steps={steps as unknown as Parameters<typeof Trace>[0]["steps"]} />);
    expect(screen.getByText("nothing new. Removed: max price. Not wanted: airlines: Delta")).toBeInTheDocument();
    expect(screen.getByText("The local model searches again: without the airline")).toBeInTheDocument();
    expect(screen.getByText("Rules search again: on other days")).toBeInTheDocument();
    expect(screen.getByText("2 found. Not checked: refundable tickets")).toBeInTheDocument();
  });

  it("says what the agent does now from the last finished step", () => {
    expect(doing([])).toBe("Reading your message");
    expect(doing([{ type: "step", step: "extract" }])).toBe("Writing the answer"); // a search starts at once
    expect(doing([{ type: "step", step: "plan", tool: "SearchHotel" }])).toBe("Searching");
    expect(doing([{ type: "step", step: "plan", tool: null }])).toBe("Writing the answer");
    const again = { type: "step", step: "plan", tool: "SearchHotel", change: "without the stars" } as const;
    expect(doing([again])).toBe("Searching without the stars");
  });
});
