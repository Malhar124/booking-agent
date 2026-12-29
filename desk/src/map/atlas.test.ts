import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Atlas, type Shapes } from "./atlas";

const BOX = { x: 0, y: 0, w: 800, h: 600 };
const NONE: Shapes = { far: [], land: [], lakes: [], countries: [], states: [] };
const [delhi, goa] = [
  { name: "Delhi", x: 46800, y: 27300 },
  { name: "Goa", x: 46200, y: 29900 },
];

/** A context that only counts: jsdom has no canvas. */
function fakeContext() {
  const calls = { fillRect: vi.fn(), quadraticCurveTo: vi.fn(), roundRect: vi.fn() };
  const rest = { canvas: {}, measureText: () => ({ width: 80 }) };
  const ctx = new Proxy<Record<string, unknown>>({ ...rest, ...calls }, { get: (t, k) => t[String(k)] ?? (() => {}) });
  return { ctx: ctx as unknown as CanvasRenderingContext2D, calls };
}

describe("Atlas", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("Path2D", class {});
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  function open() {
    const [base, top] = [fakeContext(), fakeContext()];
    const atlas = new Atlas(base.ctx, top.ctx, NONE, { blue: "b", white: "w", font: "f" }, false);
    atlas.resize(800, 600, BOX);
    vi.advanceTimersByTime(5000); // the first zoom is over
    return { atlas, world: base.calls.fillRect, lines: top.calls.quadraticCurveTo, names: top.calls.roundRect };
  }

  it("draws at once when the window changes size: a new size clears a canvas", () => {
    const { atlas, world } = open();
    world.mockClear();
    atlas.resize(700, 600, { ...BOX, w: 700 });
    expect(world).toHaveBeenCalledTimes(1); // before the next frame
    vi.advanceTimersByTime(1000);
    expect(world).toHaveBeenCalledTimes(1); // and then nothing runs
  });

  it.each([
    ["north to south", [delhi, goa]],
    ["west to east", [goa, { name: "Kolkata", x: 48800, y: 28700 }]],
    ["one city", [goa]],
  ])("shows each name in the low strip over a high panel: %s", (_, places) => {
    const { atlas, names } = open();
    atlas.resize(390, 664, { x: 0, y: 0, w: 390, h: 80 });
    atlas.show({ places, back: false });
    vi.advanceTimersByTime(8000);
    const last = names.mock.calls.slice(-places.length).map(([x, y, w, h]) => ({ x, y, end: x + w, foot: y + h }));
    for (const n of last) {
      expect(n.y).toBeGreaterThanOrEqual(0);
      expect(n.foot).toBeLessThanOrEqual(80);
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.end).toBeLessThanOrEqual(390);
    }
    const [m, n] = last.sort((p, q) => p.x - q.x);
    if (m && n) expect(m.end).toBeLessThan(n.x); // and none lies over the other
  });

  it("keeps the first line when the trip gets a way back", () => {
    const { atlas, lines } = open();
    atlas.show({ places: [delhi, goa], back: false });
    vi.advanceTimersByTime(8000);
    lines.mockClear();
    atlas.show({ places: [delhi, goa], back: true });
    vi.advanceTimersByTime(17); // one frame
    expect(lines.mock.calls.length).toBeGreaterThanOrEqual(2); // white, then blue
    lines.mockClear();
    vi.advanceTimersByTime(3000);
    expect(lines.mock.calls.length).toBeGreaterThan(4); // the way back is drawn too
  });
});
