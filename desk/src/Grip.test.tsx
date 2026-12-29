import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { Panel } from "./ui";

const grip = () => screen.getByRole("separator", { name: "Size of this window" });
const given = () => (grip().parentElement as HTMLElement).style.getPropertyValue("--bookingdesk-height");

describe("the size of the panel", () => {
  beforeEach(() => localStorage.clear());

  it("is the one of the design until the user changes it", () => {
    render(<Panel>text</Panel>);
    expect(given()).toBe("");
  });

  it("changes with the arrow keys, and stays for the next visit", async () => {
    const { unmount } = render(<Panel>text</Panel>);
    // jsdom draws nothing, so each size that it measures is 0
    grip().parentElement!.getBoundingClientRect = () => ({ width: 390, height: 532 }) as DOMRect;
    grip().focus();
    await userEvent.keyboard("{ArrowUp}");
    expect(given()).toBe("564px");
    unmount();
    render(<Panel>text</Panel>);
    expect(given()).not.toBe("");
  });

  it("ignores a kept size that is no size", () => {
    localStorage.setItem("bookingdesk-height", "1px; color: red");
    render(<Panel>text</Panel>);
    expect(given()).toBe("");
  });
});
