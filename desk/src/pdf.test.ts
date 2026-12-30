import { expect, it } from "vitest";
import { lines } from "./pdf";

const at = (x: number, y: number, str: string, width = str.length * 5, height = 10) => ({
  str,
  width,
  height,
  transform: [height, 0, 0, height, x, y],
});

it("reads a table by its rows, also when the file has it by its columns", () => {
  const byColumn = [at(10, 700, "From"), at(10, 680, "New Delhi"), at(200, 700, "Departs"), at(200, 681, "07:05")];
  expect(lines(byColumn)).toBe("From Departs\nNew Delhi 07:05");
});

it("puts a space only where the page shows one", () => {
  const price = [at(10, 500, "Total", 25), at(40, 500, "₹", 6), at(46, 500, "6,150", 25)];
  expect(lines(price)).toBe("Total ₹6,150");
});

it("reads bold words once, when the file prints them several times on one place", () => {
  const bold = [0, 0.3, 0.6].flatMap((dx) => [at(10 + dx, 500, "Mr"), at(26 + dx, 500, "Test")]);
  expect(lines(bold)).toBe("Mr Test");
  expect(lines([at(10, 500, "1"), at(15, 500, "1"), at(20, 500, "0")])).toBe("110");
  // The copies can be cut at other places: "M" + "r Test" + "Person Adult", and "Mr" + "Test Person" + "Adult".
  const cut = [at(10, 500, "M"), at(15, 500, "r Test"), at(50, 500, "Person Adult")];
  const other = [at(10.3, 500, "Mr"), at(25.3, 500, "Test Person"), at(85.3, 500, "Adult")];
  expect(lines([...cut, ...other])).toBe("Mr Test Person Adult");
  // Two lines close to each other are no copies.
  expect(lines([at(10, 500, "Delhi"), at(10, 497, "DEL")])).toContain("DEL");
});

it("leaves out what has no letters, and marks with no text", () => {
  expect(lines([at(10, 500, " "), { type: "beginMarkedContent", id: "1" }, at(10, 400, "6E 2341")])).toBe("6E 2341");
  expect(lines([])).toBe("");
});
