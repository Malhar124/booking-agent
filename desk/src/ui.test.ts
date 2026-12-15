import { describe, expect, it } from "vitest";
import { solidKey } from "./ui";

describe("solidKey", () => {
  // Each case also sets every later rule, to show that the first rule that applies wins.
  const none = { busy: false, typed: false, pending: false, open: false, asked: false };

  it("makes no key solid while the agent works", () => {
    expect(solidKey({ busy: true, typed: true, pending: true, open: true, asked: true })).toBeNull();
  });
  it("makes Send solid once the user types", () => {
    expect(solidKey({ ...none, typed: true, pending: true, open: true, asked: true })).toBe("send");
  });
  it("makes Confirm booking solid while a booking waits", () => {
    expect(solidKey({ ...none, pending: true, open: true, asked: true })).toBe("confirm");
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
