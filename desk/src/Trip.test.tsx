import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { QuickAnswers, Trip, gaps, sayDate } from "./Trip";

describe("Trip", () => {
  it("shows what is known and what the search still needs", () => {
    render(<Trip domain="hotel" known={{ destination: "San Diego" }} intent="SearchHotel" onChange={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Stay in San Diego" })).toBeInTheDocument();
    expect(screen.getByText("City").nextSibling).toHaveTextContent("San Diego");
    expect(screen.getByText("Check-in").nextSibling).toHaveTextContent("Not given yet");
    expect(gaps("SearchHotel", { destination: "San Diego" })).toEqual(["check_in_date", "number_of_days"]);
  });

  it("starts a message that changes the pressed detail", async () => {
    const change = vi.fn();
    const known = { origin_city: "New York", destination_city: "Chicago", departure_date: "March 5th" };
    render(<Trip domain="flight" known={known} intent="SearchOnewayFlight" onChange={change} />);
    expect(screen.getByRole("heading", { name: "New York to Chicago" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change Leaving: March 5th" }));
    expect(change).toHaveBeenCalledWith("Departure date: "); // "Leave on " often changed nothing
  });

  it("leaves out the facts that came with a chosen restaurant", () => {
    render(
      <Trip domain="restaurant" known={{ restaurant_name: "Il Forno", phone_number: "408" }} onChange={vi.fn()} />,
    );
    expect(screen.queryByText("408")).not.toBeInTheDocument();
  });
});

describe("QuickAnswers", () => {
  it("says a date the way the agent reads it", () => {
    const said = ["2027-03-01", "2027-03-02", "2027-03-03", "2027-03-11", "2027-03-12", "2027-03-22"].map(sayDate);
    expect(said).toEqual(["March 1st", "March 2nd", "March 3rd", "March 11th", "March 12th", "March 22nd"]);
  });

  it("sends nights as days, the unit of the slot", async () => {
    const say = vi.fn();
    render(<QuickAnswers slot="number_of_days" onSay={say} />);
    await userEvent.click(screen.getByRole("button", { name: "3 nights" }));
    expect(say).toHaveBeenCalledWith("3 nights", "3 days");
    // The extractor reads "1 days" as it stands, and the agent then finds no count in it.
    await userEvent.click(screen.getByRole("button", { name: "1 night" }));
    expect(say).toHaveBeenCalledWith("1 night", "1 day");
  });
});
