import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AgentTrace } from "@/components/AgentTrace";

describe("AgentTrace", () => {
  it("names the shown option that a typed booking took its values from", () => {
    const extract = {
      type: "step",
      step: "extract",
      values: { time: "7 pm" },
      dropped: {},
      option: "Il Forno",
    } as const;
    render(<AgentTrace steps={[extract]} busy={false} />);
    expect(screen.getByText("time: 7 pm. Other values from the shown option: Il Forno")).toBeInTheDocument();
  });
});
