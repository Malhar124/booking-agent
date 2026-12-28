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
    expect(new Set(hex.map((h) => h.toLowerCase()))).toEqual(new Set(["1b2a52", "f4f6fa", "b3261e"]));
  });

  it("makes no third tone with a colour function or opacity", () => {
    for (const [path, text] of files) {
      expect(text, path).not.toMatch(/\b(?:rgba?|hsla?|oklch|oklab|color-mix)\(|\bopacity-|opacity:\s*[\d.]/);
      expect(text, path).not.toMatch(/-(?:blue|white|error)\/\d/); // Tailwind's alpha suffix: a slash and a number after a colour name
    }
  });
});

/** Every class in the page, with the file that has it: "lg:px-5" gives ["lg:px-5", "px-5"]. */
const classes = files
  .filter(([path]) => path.endsWith(".tsx"))
  .flatMap(([path, text]) =>
    text.split(/[\s"'`]+/).map((c): [string, string, string] => [path, c, c.replace(/^.*:(?!\/)/, "")]),
  );
const wrong = (family: RegExp, allowed: RegExp) =>
  classes.filter(([, , c]) => family.test(c) && !allowed.test(c)).map(([path, c]) => `${path}: ${c}`);

describe("space and lines", () => {
  it("takes each distance from the five roles", () => {
    const family = /^-?(?:[pm][xytrbl]?|scroll-m[xytrbl]?|gap(?:-[xy])?|space-[xy])-(?:\d|\[|[a-z])/;
    expect(wrong(family, /-(?:line|near|part|apart|edge|auto|0)$/)).toEqual([
      "ui.tsx: pb-[env(safe-area-inset-bottom)]", // the phone says it
    ]);
  });

  it("has one height for everything that you press", () => {
    expect(wrong(/^(?:min-)?h-(?:key|1[0-9])$/, /-key$/)).toEqual([]);
  });

  it("draws one line, 2 px, and one ring", () => {
    expect(wrong(/^(?:border|divide)(?:-[xytrbl])?(?:-\d+|-\[.*)?$/, /-2$/)).toEqual([
      "Results.tsx: checked:border-5", // the hole in the middle of a radio
    ]);
    expect(wrong(/^decoration-\d/, /-[24]$/)).toEqual([]); // hover doubles the line
    expect(wrong(/^shadow-\[/, /inset_0_0_0_2px_/)).toEqual([]);
  });

  it("rounds by what the thing is", () => {
    expect(wrong(/^rounded(?:-|$)/, /-(?:key|block|panel|full)$/)).toEqual([]);
  });
});
