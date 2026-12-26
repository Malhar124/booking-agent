import { describe, expect, it } from "vitest";
import { shown, solidKey } from "./ui";

describe("solidKey", () => {
  // Each case also sets every later rule, to show that the first rule that applies wins.
  const none = { busy: false, typed: false, open: false, asked: false };

  it("makes no key solid while the agent works", () => {
    expect(solidKey({ busy: true, typed: true, open: true, asked: true })).toBeNull();
  });
  it("makes Send solid once the user types", () => {
    expect(solidKey({ ...none, typed: true, open: true, asked: true })).toBe("send");
  });
  it("makes the results key solid while a list is open", () => {
    expect(solidKey({ ...none, open: true, asked: true })).toBe("result");
  });
  it("makes no answer to a question solid: they are equal", () => {
    expect(solidKey({ ...none, asked: true })).toBeNull();
  });
  it("makes Send solid otherwise", () => {
    expect(solidKey(none)).toBe("send");
  });
});

it("writes a limit in rupees with Indian groups", () => {
  expect(shown("max_price", "120000", "₹")).toBe("₹1,20,000");
  expect(shown("max_price", "120000", "$")).toBe("$120,000");
});
