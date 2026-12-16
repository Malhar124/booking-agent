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
  const calls = { fillRect: vi.fn(), quadraticCurveTo: vi.fn() };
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
    return { atlas, world: base.calls.fillRect, lines: top.calls.quadraticCurveTo };
  }

  it("draws at once when the window changes size: a new size clears a canvas", () => {
    const { atlas, world } = open();
    world.mockClear();
    atlas.resize(700, 600, { ...BOX, w: 700 });
    expect(world).toHaveBeenCalledTimes(1); // before the next frame
    vi.advanceTimersByTime(1000);
    expect(world).toHaveBeenCalledTimes(1); // and then nothing runs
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
