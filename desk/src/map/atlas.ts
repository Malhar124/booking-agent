// Draws the map on two canvases: the world, redrawn only while the view moves, and the trip on top.
// Nothing runs between movements: the local model needs the GPU.
import { type Box, LOW, type Place, SIZE, type View, fit, flight, shortWay, world } from "./geo";

type Layer = { path: Path2D; box: [number, number, number, number] }[];
export interface Shapes {
  far: number[][];
  land: number[][];
  lakes: number[][];
  countries: number[][];
  states: number[][];
}
export interface Trip {
  places: Place[]; // none: the whole world; one: a city; two: a flight
  back: boolean; // a round trip has a second line
}

const DRAW = 900; // ms for a line
const POP = 420; // ms for a dot and its ring
const LAP = 1900; // ms for one run of the plane
const clamp = (t: number) => Math.max(0, Math.min(1, t));
const easeOut = (t: number) => 1 - (1 - clamp(t)) ** 4;
const easeInOut = (t: number) => (clamp(t) < 0.5 ? 8 * clamp(t) ** 4 : 1 - 8 * (1 - clamp(t)) ** 4);
// A jet from above, nose up, 524 wide.
const JET =
  "M0-330C24-318 31-262 31-214L31-70 262 84 262 124 31 62 26 196 92 250 92 280 0 254-92 280-92 250-26 196-31 62-262 124-262 84-31-70-31-214C-31-262-24-318 0-330Z";

function layer(shapes: number[][], closed: boolean): Layer {
  return shapes.map((steps) => {
    const path = new Path2D();
    let [x, y, x0, y0, x1, y1] = [0, 0, Infinity, Infinity, -Infinity, -Infinity];
    for (let i = 0; i < steps.length; i += 2) {
      x += steps[i]!;
      y += steps[i + 1]!;
      if (i) path.lineTo(x, y);
      else path.moveTo(x, y);
      [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
    }
    if (closed) path.closePath();
    return { path, box: [x0, y0, x1, y1] };
  });
}

type Point = [number, number];
const mid = (b: Box): Point => [b.x + b.w / 2, b.y + b.h / 2];
/** A line between two points that bows to one side. */
function bow(a: Point, b: Point, side: 1 | -1) {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
  const lift = Math.min(Math.hypot(dx, dy) * 0.36, 260) * side * (dx >= 0 ? 1 : -1);
  const d = Math.hypot(dx, dy) || 1;
  const c: Point = [(a[0] + b[0]) / 2 + (dy / d) * lift, (a[1] + b[1]) / 2 - (dx / d) * lift];
  const mix = (p: Point, q: Point, t: number): Point => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
  return {
    /** The first part of the line, up to `t`. */
    trace(ctx: CanvasRenderingContext2D, t: number) {
      const [p, q] = [mix(a, c, t), mix(c, b, t)];
      ctx.beginPath();
      ctx.moveTo(...a);
      ctx.quadraticCurveTo(...p, ...mix(p, q, t));
    },
    at(t: number): { point: Point; angle: number } {
      const [p, q] = [mix(a, c, t), mix(c, b, t)];
      return { point: mix(p, q, t), angle: Math.atan2(q[1] - p[1], q[0] - p[0]) };
    },
  };
}

export class Atlas {
  private layers: Record<keyof Shapes, Layer>;
  private jet = new Path2D(JET);
  private box: Box = { x: 0, y: 0, w: 1, h: 1 };
  private size = { w: 1, h: 1, d: 1 };
  private view: View | null = null;
  private move: { at: (t: number) => View; start: number; time: number } | null = null;
  private trip: Trip = { places: [], back: false };
  private born = new Map<string, number>(); // when each dot and line starts to show
  private searching = false;
  private lap = 0; // when the plane left; 0: it does not fly
  private frame = 0;
  private moved = true;

  constructor(
    private base: CanvasRenderingContext2D,
    private top: CanvasRenderingContext2D,
    shapes: Shapes,
    private tone: { blue: string; white: string; font: string },
    private still: boolean, // the user wants less motion: jump to each end state
  ) {
    this.layers = {
      far: layer(shapes.far, true),
      land: layer(shapes.land, true),
      lakes: layer(shapes.lakes, true),
      countries: layer(shapes.countries, false),
      states: layer(shapes.states, false),
    };
  }

  resize(w: number, h: number, box: Box) {
    const d = Math.min(devicePixelRatio || 1, 2);
    const [same, old] = [w === this.size.w && h === this.size.h && d === this.size.d, this.box];
    if (!same) for (const { canvas } of [this.base, this.top]) [canvas.width, canvas.height] = [w * d, h * d];
    this.size = { w, h, d };
    this.box = box;
    const to = this.target();
    if (!this.view) {
      this.view = to;
      this.fly({ ...to, k: to.k * 0.55 }, to, 1800); // once: the world comes nearer
    } else if (same) {
      // Only the panel changed: the same picture, measured from the new middle, then fly.
      const { x, y, k } = this.view;
      this.fly({ x: x + (mid(box)[0] - mid(old)[0]) / k, y: y + (mid(box)[1] - mid(old)[1]) / k, k }, to);
    } else {
      this.move = null;
      this.view = to;
    }
    this.moved = true;
    // Now, not in the next frame: a new size clears the canvas, and the screen would show it empty.
    cancelAnimationFrame(this.frame);
    this.tick(performance.now());
  }

  show(trip: Trip) {
    const [a, b] = trip.places;
    const places = a && b ? (a.x === b.x && a.y === b.y ? [a] : [a, shortWay(a, b)]) : trip.places;
    const key = (t: Trip) => t.places.map((p) => `${p.name}@${p.x}`).join();
    const next = { places, back: trip.back };
    const same = key(next) === key(this.trip);
    if (same && next.back === this.trip.back) return;
    const now = performance.now();
    const old = new Set(this.trip.places.map((p) => p.name));
    this.trip = next;
    this.lap = 0;
    if (!this.view) return; // the first resize places the view
    const to = this.target();
    const time = this.fly(this.view, to);
    // Cause, then effect: the view arrives, the first dot lands, the line leaves it, the second lands.
    const from = this.born;
    this.born = new Map();
    const land = now + time * 0.62;
    if (a) this.born.set(a.name, old.has(a.name) ? (from.get(a.name) ?? now) : land);
    if (a && b && places.length > 1) {
      // Only the way back is new: the first line stays as it is.
      const leaves = same ? (from.get("line") ?? 0) : (old.has(a.name) ? now + time * 0.5 : land) + 120;
      this.born.set("line", leaves);
      this.born.set(b.name, leaves + DRAW * 0.8);
      if (trip.back) this.born.set("back", Math.max(now, leaves + DRAW));
    }
    this.run();
  }

  search(on: boolean) {
    if (on === this.searching) return;
    this.searching = on;
    if (on && !this.still) this.lap = Math.max(performance.now(), (this.born.get("line") ?? 0) + DRAW);
    this.run();
  }

  stop() {
    cancelAnimationFrame(this.frame);
    this.frame = -1;
  }

  private target(): View {
    return this.trip.places.length ? fit(this.trip.places, this.box) : world(this.box);
  }

  /** Starts a flight and returns its time. A flight that still runs is left from where it is. */
  private fly(from: View, to: View, fixed?: number): number {
    if (this.still) {
      this.view = to;
      this.moved = true;
      return 0;
    }
    // Go the short way round the world.
    const x = to.x - Math.round((to.x - from.x) / SIZE) * SIZE;
    const shift = to.x - x;
    const { at, length } = flight({ ...from, x: from.x + shift }, to, this.box.w);
    const time = fixed ?? Math.max(700, Math.min(2200, length * 420));
    this.move = { at, start: performance.now(), time };
    return time;
  }

  private run() {
    if (this.frame === 0) this.frame = requestAnimationFrame(this.tick);
  }

  private tick = (now: number) => {
    this.frame = 0;
    if (!this.view) return;
    if (this.move) {
      const t = (now - this.move.start) / this.move.time;
      this.view = this.move.at(easeInOut(t));
      this.moved = true;
      if (t >= 1) this.move = null;
    }
    if (this.moved) this.drawWorld(this.view);
    this.moved = false;
    const busy = this.drawTrip(this.view, now);
    if (busy || this.move) this.run();
  };

  private drawWorld({ x, y, k }: View) {
    const { base: ctx, box, size, tone, layers } = this;
    const { w, h, d } = size;
    const [cx, cy] = mid(box);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = tone.blue;
    ctx.fillRect(0, 0, w * d, h * d);
    ctx.lineJoin = "round";
    const [left, right] = [x - cx / k, x + (w - cx) / k];
    const [up, down] = [y - cy / k, y + (h - cy) / k];
    for (let turn = Math.floor(left / SIZE); turn <= Math.floor(right / SIZE); turn++) {
      const off = turn * SIZE;
      ctx.setTransform(k * d, 0, 0, k * d, (cx + (off - x) * k) * d, (cy - y * k) * d);
      const each = (l: Layer, draw: (p: Path2D) => void) => {
        for (const { path, box: b } of l)
          if (b[2] + off > left && b[0] + off < right && b[3] > up && b[1] < down) draw(path);
      };
      ctx.fillStyle = tone.white;
      each(k < 0.035 ? layers.far : layers.land, (p) => ctx.fill(p));
      ctx.strokeStyle = tone.blue;
      ctx.lineWidth = 1 / k;
      if (k > 0.05) each(layers.states, (p) => ctx.stroke(p));
      ctx.lineWidth = (k > 0.05 ? 2 : 1) / k;
      if (k > 0.02) each(layers.countries, (p) => ctx.stroke(p));
      ctx.fillStyle = tone.blue;
      if (k > 0.02) each(layers.lakes, (p) => ctx.fill(p));
    }
  }

  /** Draws the dots, the lines, the names and the plane. True while one of them still moves. */
  private drawTrip(view: View, now: number): boolean {
    const { top: ctx, box, size, tone, trip } = this;
    ctx.setTransform(size.d, 0, 0, size.d, 0, 0);
    ctx.clearRect(0, 0, size.w, size.h);
    ctx.lineCap = ctx.lineJoin = "round";
    const at = (p: Place): Point => [
      box.x + box.w / 2 + (p.x - view.x) * view.k,
      box.y + box.h / 2 + (p.y - view.y) * view.k,
    ];
    let busy = false;
    const since = (key: string, time: number) => {
      const t = this.still ? 1 : (now - (this.born.get(key) ?? 0)) / time;
      if (t < 1) busy = true;
      return t;
    };
    const [a, b] = trip.places;
    const out = a && b ? bow(at(a), at(b), 1) : null;
    if (a && b && out) {
      for (const [key, line] of [["line", out] as const, ["back", trip.back && bow(at(b), at(a), 1)] as const]) {
        if (!line) continue;
        const t = easeInOut(since(key, DRAW));
        if (t <= 0) continue;
        for (const [width, color] of [[12, tone.white] as const, [6, tone.blue] as const]) {
          line.trace(ctx, t);
          ctx.lineWidth = width;
          ctx.strokeStyle = color;
          ctx.stroke();
        }
      }
    }
    const spots = trip.places.map((p) => ({ p, xy: at(p), t: since(p.name, POP) }));
    for (const { xy, t } of spots) {
      if (t <= 0) continue;
      this.ring(xy, t);
      const r = 11 * (0.5 + 0.5 * easeOut(t));
      ctx.beginPath();
      ctx.arc(...xy, r, 0, 7);
      ctx.fillStyle = tone.blue;
      ctx.lineWidth = 5;
      ctx.strokeStyle = tone.white;
      ctx.stroke();
      ctx.fill();
    }
    // Two dots close together, or one over the other: the name of the upper one goes above it.
    const [m, n] = spots;
    const upper = m && n && Math.abs(m.xy[0] - n.xy[0]) < 190 ? (m.xy[1] < n.xy[1] ? m : n) : null;
    const west = m && n && (m.xy[0] <= n.xy[0] ? m : n);
    for (const s of spots) {
      const side = box.h < LOW ? (s === west ? "left" : "right") : s === upper ? "above" : "below";
      if (s.t > 0) this.name(s.p.name, s.xy, easeOut(s.t), side);
    }

    if (this.lap) {
      const run = (now - this.lap) / LAP;
      if (!this.searching && run >= 1) this.lap = 0;
      else {
        busy = true;
        if (run >= 1) this.lap = now;
        if (out) {
          if (run > 0) this.plane(out.at(easeInOut(run) * 0.96 + 0.02));
        } else if (spots[0]) this.ring(spots[0].xy, run); // one city: rings go out from it
      }
    }
    return busy;
  }

  private ring(xy: Point, t: number) {
    if (t <= 0 || t >= 1) return;
    const { top: ctx, tone } = this;
    const r = 12 + 52 * easeOut(t);
    for (const [width, color] of [[10, tone.white] as const, [5, tone.blue] as const]) {
      ctx.beginPath();
      ctx.arc(...xy, r, 0, 7);
      ctx.lineWidth = width * (1 - t); // thinner, not fainter: a fade makes a third tone
      ctx.strokeStyle = color;
      ctx.stroke();
    }
  }

  private name(text: string, [x, y]: Point, t: number, side: "above" | "below" | "left" | "right") {
    const { top: ctx, box, tone } = this;
    ctx.font = tone.font;
    const w = Math.min(ctx.measureText(text).width, box.w - 48) + 28;
    const from = side === "left" ? x - w - 22 : side === "right" ? x + 22 : x - w / 2;
    const left = Math.max(box.x + 8, Math.min(from, box.x + box.w - w - 8));
    const top = side === "above" ? y - 60 : side === "below" ? y + 22 : y - 19;
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(left + (w / 2) * (1 - t), top, w * t, 38, 19); // it opens from the middle
    ctx.fillStyle = tone.blue;
    ctx.strokeStyle = tone.white;
    ctx.lineWidth = 4;
    ctx.stroke();
    ctx.fill();
    ctx.clip();
    ctx.fillStyle = tone.white;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, left + w / 2, top + 20, w - 28);
    ctx.restore();
  }

  private plane({ point, angle }: { point: Point; angle: number }) {
    const { top: ctx, tone } = this;
    ctx.save();
    ctx.translate(...point);
    ctx.rotate(angle + Math.PI / 2);
    ctx.scale(0.085, 0.085);
    ctx.lineWidth = 90;
    ctx.strokeStyle = tone.white;
    ctx.stroke(this.jet);
    ctx.fillStyle = tone.blue;
    ctx.fill(this.jet);
    ctx.restore();
  }
}
