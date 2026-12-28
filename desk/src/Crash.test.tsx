import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { Crash } from "./Crash";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

function Broken(): never {
  throw new Error("no plan");
}

it("shows a page with two ways out when a part of the page breaks", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {}); // React writes the error there
  sessionStorage.setItem("bookingdesk-trip", "b".repeat(32));
  const reload = vi.fn();
  render(
    <Crash reload={reload}>
      <Broken />
    </Crash>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("This page stopped working");
  await userEvent.click(screen.getByRole("button", { name: "Load the page again" }));
  expect(sessionStorage.getItem("bookingdesk-trip")).not.toBeNull(); // the same trip opens again
  await userEvent.click(screen.getByRole("button", { name: "Start a new trip" }));
  expect(sessionStorage.getItem("bookingdesk-trip")).toBeNull(); // a trip that breaks the page does not open again
  expect(reload).toHaveBeenCalledTimes(2);
});

it("shows the page when nothing breaks", () => {
  render(<Crash>Where to?</Crash>);
  expect(screen.getByText("Where to?")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});
