import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Trace } from "./Trace";

describe("Trace", () => {
  it("names the shown option that a typed booking took its values from", () => {
    const extract = {
      type: "step",
      step: "extract",
      values: { time: "7 pm" },
      dropped: {},
      option: "Il Forno",
    } as const;
    render(<Trace steps={[extract]} busy={false} />);
    expect(screen.getByText("time: 7 pm. Other values from the shown option: Il Forno")).toBeInTheDocument();
  });

  it("tells a hand-off from a booking that waits for a confirm", () => {
    const steps = [
      { type: "step", step: "tool", intent: "ReserveHotel", handoff: "Bahia Resort Hotel" },
      { type: "step", step: "tool", intent: "ReserveHotel", handoff: null },
      { type: "step", step: "tool", intent: "SearchHotel", found: 0, note: "Live hotel prices are off." },
    ] as const;
    render(<Trace steps={[...steps]} busy={false} />);
    expect(screen.getByText("gives the link to Bahia Resort Hotel")).toBeInTheDocument();
    expect(screen.getByText("no one shown option")).toBeInTheDocument();
    expect(screen.getByText("0 found. Live hotel prices are off.")).toBeInTheDocument();
  });

  it("names the missing slots in words", () => {
    render(
      <Trace
        steps={[{ type: "step", step: "tool", intent: "SearchHotel", missing: ["check_in_date"] }]}
        busy={false}
      />,
    );
    expect(screen.getByText("asks for check in date")).toBeInTheDocument();
  });
});
