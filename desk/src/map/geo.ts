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
/** The region is a country, or a US state or Canadian province: "ES", "US-ME", "CA-ON". */
export type CityRow = [name: string, x: number, y: number, region: string];

export const SIZE = 65536;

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
  kiev: "kyiv",
  madras: "chennai",
  prayagraj: "allahabad",
  gurugram: "gurgaon",
  mysuru: "mysore",
  goa: "panaji",
  bali: "denpasar",
};
// The browser knows the names of countries, but not of states and provinces.
const PARTS: Record<string, string> = Object.fromEntries(
  (
    "US-AL Alabama,US-AK Alaska,US-AZ Arizona,US-AR Arkansas,US-CA California,US-CO Colorado,US-CT Connecticut," +
    "US-DE Delaware,US-DC District of Columbia,US-FL Florida,US-GA Georgia,US-HI Hawaii,US-ID Idaho,US-IL Illinois," +
    "US-IN Indiana,US-IA Iowa,US-KS Kansas,US-KY Kentucky,US-LA Louisiana,US-ME Maine,US-MD Maryland," +
    "US-MA Massachusetts,US-MI Michigan,US-MN Minnesota,US-MS Mississippi,US-MO Missouri,US-MT Montana," +
    "US-NE Nebraska,US-NV Nevada,US-NH New Hampshire,US-NJ New Jersey,US-NM New Mexico,US-NY New York," +
    "US-NC North Carolina,US-ND North Dakota,US-OH Ohio,US-OK Oklahoma,US-OR Oregon,US-PA Pennsylvania," +
    "US-RI Rhode Island,US-SC South Carolina,US-SD South Dakota,US-TN Tennessee,US-TX Texas,US-UT Utah," +
    "US-VT Vermont,US-VA Virginia,US-WA Washington,US-WV West Virginia,US-WI Wisconsin,US-WY Wyoming," +
    "CA-AB Alberta,CA-BC British Columbia,CA-MB Manitoba,CA-NB New Brunswick,CA-NL Newfoundland and Labrador," +
    "CA-NS Nova Scotia,CA-NT Northwest Territories,CA-NU Nunavut,CA-ON Ontario,CA-PE Prince Edward Island," +
    "CA-QC Quebec,CA-SK Saskatchewan,CA-YT Yukon"
  )
    .split(",")
    .map((s) => [s.slice(0, 5), s.slice(6)]),
);
const ALSO: Record<string, string[]> = { US: ["usa"], GB: ["uk", "england", "scotland", "wales"], AE: ["uae"] };
const COUNTRIES = new Intl.DisplayNames("en", { type: "region" });

/** Lower case with no accents. "Saint", "St." and "St" at the start are the same word. */
const plain = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(saint|st\.?) /, "st ");

/** True for "ME", "Maine", "US", "USA" and "United States" with the region "US-ME". */
function isIn(region: string, said: string): boolean {
  const [country = "", part] = region.split("-");
  const names = [country, part, PARTS[region], COUNTRIES.of(country), ...(ALSO[country] ?? [])];
  return names.some((n) => n && plain(n) === said);
}

/**
 * The city that the user means, or null. Rows come with the largest city first, so a shared name is
 * the largest one, unless the user gives its region ("Portland, Maine").
 */
export function findCity(rows: CityRow[], said: string): Place | null {
  const [town = "", ...after] = said.split(",").map((s) => s.trim());
  const name = ALIASES[plain(said)] ?? ALIASES[plain(town)] ?? plain(town);
  const same = rows.filter((r) => plain(r[0]) === name);
  // A region that no city has ("Île-de-France") does not count.
  const regions = after.length ? [...new Set(rows.map((r) => r[3]))] : [];
  const given = after.map(plain).filter((p) => regions.some((r) => isIn(r, p)));
  const row = same.find((r) => given.every((p) => isIn(r[3], p)));
  return row ? { name: town, x: row[1], y: row[2] } : null;
}

/** `b` on the copy of the world that is nearest to `a`: Tokyo to Los Angeles crosses the Pacific. */
export function shortWay(a: Place, b: Place): Place {
  const turns = Math.round((a.x - b.x) / SIZE);
  return turns ? { ...b, x: b.x + turns * SIZE } : b;
}

/** Pixels: a strip of map that is lower has no room for a name over and under the dots. */
export const LOW = 160;
const NEAR = 1500; // units across the view of one city: about 900 km at the equator

/** The view that shows all the places in the free part of the screen, with room for the line. */
export function fit(places: Place[], box: Box): View {
  const xs = places.map((p) => p.x);
  const ys = places.map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  // Room for the names: beside, above and below the dots, or in a low strip only beside them.
  const [w, h] =
    box.h < LOW
      ? [Math.max(box.w - 320, box.w * 0.15), box.h - 50]
      : [Math.max(box.w - 220, box.w * 0.55), Math.max(box.h - 180, box.h * 0.2)];
  const k = Math.min(w / Math.max(x1 - x0, 1), h / Math.max(y1 - y0, 1), Math.max(box.w, box.h) / NEAR);
  // The line bows up from the places: hold them a little under the middle, but keep 70 px under the
  // lower dot for its name.
  const room = Math.max(box.h / 2 - 70 - ((y1 - y0) * k) / 2, 0);
  const rise = places.length > 1 ? Math.min(Math.hypot(x1 - x0, y1 - y0) * 0.1, Math.min(box.h * 0.1, room) / k) : 0;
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
