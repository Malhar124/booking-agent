// The sums behind the map: where a city is, and how the view moves. No drawing here.

/** A place in map units: the world is SIZE units wide, in Web Mercator. */
export interface Place {
  name: string;
  x: number;
  y: number;
}
/** The map unit at the middle of the free part of the screen, and the pixels for each unit. */
export interface View {
  x: number;
  y: number;
  k: number;
}
/** The part of the screen that the panel leaves free. */
export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}
export type CityRow = [name: string, x: number, y: number, state?: string];

export const SIZE = 65536;
const BAY_AREA = { x: 10480, y: 25340 }; // San Francisco

const ALIASES: Record<string, string> = {
  "new york": "new york city",
  nyc: "new york city",
  ny: "new york city",
  sf: "san francisco",
  sfo: "san francisco",
  "san fran": "san francisco",
  la: "los angeles",
  lax: "los angeles",
  "chi-town": "chicago",
  atl: "atlanta",
  sd: "san diego",
  vegas: "las vegas",
  philly: "philadelphia",
  washington: "washington, d.c.",
  "washington dc": "washington, d.c.",
  cdmx: "mexico city",
  "ciudad de mexico": "mexico city",
  kl: "kuala lumpur",
  bangalore: "bengaluru",
  bombay: "mumbai",
  calcutta: "kolkata",
  madras: "chennai",
  prayagraj: "allahabad",
  gurugram: "gurgaon",
  mysuru: "mysore",
  goa: "panaji",
  bali: "denpasar",
};
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/\s+/g, " ").trim();

/**
 * The city that the user means, or null. Rows come with the largest city first, so a shared name is
 * the largest one, unless the user gives a US state ("Portland, ME"). The sample restaurants are
 * all near San Francisco, so `local` takes the nearest one: their Dublin is not in Ireland.
 */
export function findCity(rows: CityRow[], said: string, local = false): Place | null {
  const [town = "", state] = said.split(",").map((s) => s.trim());
  const full = plain(said);
  const name = ALIASES[full] ?? ALIASES[plain(town)] ?? plain(town);
  const same = rows.filter((r) => plain(r[0]) === name);
  const away = (r: CityRow) => Math.hypot(r[1] - BAY_AREA.x, r[2] - BAY_AREA.y);
  const row = local
    ? same.sort((a, b) => away(a) - away(b))[0]
    : (same.find((r) => r[3] && r[3] === state?.toUpperCase()) ?? same[0]);
  return row ? { name: town, x: row[1], y: row[2] } : null;
}

/** `b` on the copy of the world that is nearest to `a`: Tokyo to Los Angeles crosses the Pacific. */
export function shortWay(a: Place, b: Place): Place {
  const turns = Math.round((a.x - b.x) / SIZE);
  return turns ? { ...b, x: b.x + turns * SIZE } : b;
}

const NEAR = 1500; // units across the view of one city: about 900 km at the equator

/** The view that shows all the places in the free part of the screen, with room for the line. */
export function fit(places: Place[], box: Box): View {
  const xs = places.map((p) => p.x);
  const ys = places.map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  // Room for the names: beside, above and below the dots.
  const k = Math.min(
    Math.max(box.w - 220, box.w * 0.55) / Math.max(x1 - x0, 1),
    Math.max(box.h - 180, box.h * 0.2) / Math.max(y1 - y0, 1),
    Math.max(box.w, box.h) / NEAR,
  );
  // The line bows up from the places: hold them a little under the middle.
  const rise = places.length > 1 ? Math.min(Math.hypot(x1 - x0, y1 - y0) * 0.1, (box.h * 0.1) / k) : 0;
  return { x: (x0 + x1) / 2, y: (y0 + y1) / 2 - rise, k };
}

/** The whole world, for the first screen. */
export const world = (box: Box): View => ({ x: SIZE * 0.42, y: SIZE * 0.365, k: Math.max(box.w, box.h) / SIZE });

/**
 * A flight from one view to another that zooms out, moves, and zooms in, at a speed that looks
 * constant: van Wijk and Nuij, "Smooth and efficient zooming and panning" (2003).
 * `length` is how far it feels, to set the time.
 */
export function flight(from: View, to: View, span: number): { at: (t: number) => View; length: number } {
  const RHO = 1.3;
  const [w0, w1] = [span / from.k, span / to.k];
  const [dx, dy] = [to.x - from.x, to.y - from.y];
  const d = Math.hypot(dx, dy);
  if (d < 1e-3 * w0) {
    const length = Math.abs(Math.log(w1 / w0)) / RHO;
    return { length, at: (t) => ({ x: from.x + t * dx, y: from.y + t * dy, k: from.k * (to.k / from.k) ** t }) };
  }
  const b = (w: number, sign: number) => (w1 ** 2 - w0 ** 2 + sign * RHO ** 4 * d ** 2) / (2 * w * RHO ** 2 * d);
  const r = (x: number) => Math.log(Math.sqrt(x ** 2 + 1) - x);
  const [r0, r1] = [r(b(w0, 1)), r(b(w1, -1))];
  const length = (r1 - r0) / RHO;
  return {
    length,
    at(t) {
      if (t >= 1) return to;
      const s = t * length;
      const u = (w0 / (RHO ** 2 * d)) * (Math.cosh(r0) * Math.tanh(RHO * s + r0) - Math.sinh(r0));
      return { x: from.x + u * dx, y: from.y + u * dy, k: (from.k * Math.cosh(RHO * s + r0)) / Math.cosh(r0) };
    },
  };
}
