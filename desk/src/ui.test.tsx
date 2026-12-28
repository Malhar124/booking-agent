import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Checks, OpenLink } from "./Results";
import { Fold, Mark } from "./ui";

const drawing = (e: Element | null) => e?.querySelector("svg")?.innerHTML;

describe("icons (ADR-025)", () => {
  it("gives Met, Not met and Not checked three different marks", () => {
    render(
      <Checks
        checks={[
          { wish: "with a pool", result: "met" },
          { wish: "near the beach", result: "not checked" },
          { wish: "under ₹45,000", result: "not met" },
        ]}
      />,
    );
    const marks = screen.getAllByRole("listitem").map(drawing);
    expect(marks).not.toContain(undefined);
    expect(new Set(marks).size).toBe(3);
  });

  it("shows that a link opens a new tab", () => {
    render(<OpenLink link={{ site: "Aviasales", url: "https://www.aviasales.com/" }} />);
    expect(drawing(screen.getByRole("link", { name: "Open on Aviasales, opens in a new tab" }))).toBeTruthy();
  });

  it("shows that a title opens and closes, and hides the sign from a screen reader", () => {
    render(<Fold title="Why this plan">Because.</Fold>);
    const title = screen.getByText("Why this plan");
    expect(drawing(title)).toBeTruthy();
    expect(title.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("marks a known city with its icon, and a missing one with the hollow dot", () => {
    const { container, rerender } = render(<Mark name="To" known />);
    expect(drawing(container)).toBeTruthy();
    rerender(<Mark name="To" known={false} />);
    expect(drawing(container)).toBeUndefined();
    expect(container.querySelector(".rounded-full")).not.toHaveClass("bg-white");
    rerender(<Mark name="Travellers" known />); // no icon of its own: the full dot
    expect(container.querySelector(".rounded-full")).toHaveClass("bg-white");
  });
});
