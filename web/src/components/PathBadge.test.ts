import { describe, expect, it } from "vitest";
import { reasonSentence } from "./PathBadge";

describe("reasonSentence", () => {
  it("names a failed cloud status and does not call a forced route a fallback", () => {
    expect(reasonSentence("cloud_503")).toBe("Fell back because the cloud returned 503.");
    expect(reasonSentence("breaker_open")).toBe("Fell back because the circuit breaker is open.");
    expect(reasonSentence("forced_local")).toBe("The Route setting forced the local path.");
  });
});
