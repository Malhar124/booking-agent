import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Details, OpenLink, Results, cheapest } from "./Results";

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

describe("cheapest", () => {
  it("selects the lowest price first", () => {
    expect(cheapest([{ price: "1,120 USD" }, { price: "96 USD" }, {}])).toBe(1);
  });

  it("selects the first row of a tie, and the first row when no row has a price", () => {
    expect(cheapest([{ price: "120 USD" }, { price: "96 USD" }, { price: "96 USD" }])).toBe(1);
    expect(cheapest([{ price_per_night: "$90" }, { price_per_night: "$90" }])).toBe(0);
    expect(cheapest([{ restaurant_name: "Il Forno" }, { restaurant_name: "Zola" }])).toBe(0);
  });
});

describe("cheapest, for a price in total", () => {
  it("reads the number before the words", () => {
    expect(cheapest([{ price: "584 USD in total" }, { price: "316 USD in total" }])).toBe(1);
  });
});

describe("cheapest, for a price for one adult", () => {
  it("does not read the number of adults as a part of the price", () => {
    expect(cheapest([{ price: "96 USD for 1 adult" }, { price: "584 USD in total" }])).toBe(0);
  });
});

describe("Results", () => {
  const flight = {
    airlines: "Alaska Airlines",
    origin_airport: "EWR",
    destination_airport: "SNA",
    outbound_departure_time: "09:00",
    number_stops: "1",
    price: "230 USD",
  };
  const show = (option: Record<string, string>) =>
    render(<Results options={[option]} picked={0} onPick={() => undefined} />);

  it("shows the airports of a flight with its stops", () => {
    show(flight);
    expect(screen.getByText("EWR to SNA, 1 stop")).toBeVisible();
  });

  it("shows the stops of both ways of a round trip", () => {
    show({ ...flight, inbound_departure_time: "18:59", return_stops: "0" });
    expect(screen.getByText("Out: EWR to SNA, 1 stop")).toBeVisible();
    expect(screen.getByText("Return: Nonstop")).toBeVisible();
  });

  it("says where to choose the return flight when the service gives only the way out", () => {
    show({ ...flight, return_flight: "choose it on Google Flights" });
    expect(screen.getByText("Out: EWR to SNA, 1 stop")).toBeVisible();
    expect(screen.getByText("Return: choose it on Google Flights")).toBeVisible();
  });

  it("puts the words after a price on a small line, so that the name keeps its width", () => {
    show({ ...flight, price: "316 USD in total" });
    expect(screen.getByText("316 USD")).toBeVisible();
    expect(screen.getByText("in total")).toHaveClass("text-small");
  });

  it("shows the day of a flight that is on another day", () => {
    show({ ...flight, departure_date: "March 6th", return_date: "March 10th", price: "96 USD for 1 adult" });
    expect(screen.getByText("March 6th to March 10th")).toBeVisible();
    expect(screen.getByText("for 1 adult")).toHaveClass("text-small");
  });

  it("says where to find the return stops when the service gives none", () => {
    show({ ...flight, inbound_departure_time: "18:59" });
    expect(screen.getByText("Return stops: see site")).toBeVisible();
  });
});
