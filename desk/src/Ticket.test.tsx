import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Details, OpenLink } from "./Ticket";

describe("OpenLink", () => {
  it("shows no link that is not https", () => {
    const { container } = render(<OpenLink link={{ site: "Evil", url: "javascript:alert(1)" }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says that the link opens a new tab", () => {
    render(<OpenLink link={{ site: "Booking.com", url: "https://www.booking.com/" }} />);
    expect(screen.getByRole("link")).toHaveAccessibleName("Open on Booking.com, opens in a new tab");
  });
});

describe("Details", () => {
  it("says Yes, No and Nonstop instead of raw values", () => {
    render(<Details values={{ serves_alcohol: "True", has_live_music: "False", number_stops: "0" }} />);
    expect(screen.getByText("Serves alcohol").nextSibling).toHaveTextContent("Yes");
    expect(screen.getByText("Has live music").nextSibling).toHaveTextContent("No");
    expect(screen.getByText("Stops").nextSibling).toHaveTextContent("Nonstop");
  });
});
