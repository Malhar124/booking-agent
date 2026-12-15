import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Every source file and the page head, as text, read from disk: Vitest empties CSS imports.
// Tests are left out: they name colours to check them.
const src = import.meta.dirname;
const files: [string, string][] = readdirSync(src, { recursive: true, encoding: "utf8" })
  .filter((f) => /\.(tsx?|css)$/.test(f) && !f.includes(".test."))
  .map((f) => [f, readFileSync(join(src, f), "utf8")]);
files.push(["index.html", readFileSync(join(src, "..", "index.html"), "utf8")]);

describe("colours", () => {
  it("uses only the three tones of the design", () => {
    const hex = files.flatMap(([, text]) => [...text.matchAll(/(?:#|%23)([0-9a-f]{3,8})\b/gi)].map((m) => m[1]!));
    expect(new Set(hex.map((h) => h.toLowerCase()))).toEqual(new Set(["e6e8e5", "1d1e1c", "b3261e"]));
  });

  it("makes no third tone with a colour function or opacity", () => {
    for (const [path, text] of files) {
      expect(text, path).not.toMatch(/\b(?:rgba?|hsla?|oklch|oklab|color-mix)\(|\bopacity-|opacity:\s*[\d.]/);
      expect(text, path).not.toMatch(/-(?:light|dark|error)\/\d/); // Tailwind's alpha suffix: a slash and a number after a colour name
    }
  });
});
