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

it("leaves out what has no letters, and marks with no text", () => {
  expect(lines([at(10, 500, " "), { type: "beginMarkedContent", id: "1" }, at(10, 400, "6E 2341")])).toBe("6E 2341");
  expect(lines([])).toBe("");
});
