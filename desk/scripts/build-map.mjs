// Writes src/map/world.json and src/map/cities.json. Run it only to change the map:
//   npm i --no-save --prefix /tmp/map all-the-cities@3 && node scripts/build-map.mjs /tmp/map
// Shapes: Natural Earth (public domain). Cities: GeoNames (CC BY 4.0), through all-the-cities.
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const NATURAL_EARTH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson";
const SIZE = 65536; // the world is SIZE units wide in Web Mercator: about 600 m a unit at the equator

const project = ([lon, lat]) => {
  const s = Math.sin((Math.max(-84, Math.min(84, lat)) * Math.PI) / 180);
  return [(lon / 360 + 0.5) * SIZE, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * SIZE];
};

/** How much larger than at the equator Web Mercator draws an area at this height on the map. */
const swell = (y) => Math.cosh(Math.PI * (1 - (2 * y) / SIZE)) ** 2;

/** After Visvalingam: drops points that make a small triangle, until each one is over `min`. */
function simplify(points, min) {
  const p = points.map((q, i) => ({ q, prev: i - 1, next: i + 1 }));
  const area = (i) => {
    const [a, b, c] = [p[p[i].prev].q, p[i].q, p[p[i].next].q];
    return Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2;
  };
  const gone = new Set();
  for (let again = true; again;) {
    again = false;
    for (let i = p[0].next; i < points.length - 1; i = p[i].next) {
      if (area(i) >= min * swell(p[i].q[1])) continue;
      gone.add(i);
      p[p[i].prev].next = p[i].next;
      p[p[i].next].prev = p[i].prev;
      again = true;
      i = p[i].next; // not the neighbour in the same pass: the loss spreads evenly
      if (i >= points.length - 1) break;
    }
  }
  return points.filter((_, i) => !gone.has(i));
}

/** Whole units, each point as the step from the one before: [x, y, dx, dy, ...]. */
function pack(points, min) {
  const out = [];
  let [x, y] = [0, 0];
  for (const q of simplify(points.map(project), min)) {
    const [nx, ny] = q.map(Math.round);
    if (out.length && nx === x && ny === y) continue;
    out.push(nx - x, ny - y);
    [x, y] = [nx, ny];
  }
  return out;
}

const rings = (g) => (g.type === "Polygon" ? g.coordinates : g.type === "MultiPolygon" ? g.coordinates.flat() : []);
const lines = (g) => (g.type === "LineString" ? [g.coordinates] : g.type === "MultiLineString" ? g.coordinates : []);
const layer = async (name, parts, min, keep = () => true) => {
  const r = await fetch(`${NATURAL_EARTH}/${name}.geojson`);
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  const { features } = await r.json();
  return features
    .filter((f) => f.geometry && keep(f.properties))
    .flatMap((f) => parts(f.geometry))
    .map((points) => pack(points, min))
    .filter((a) => a.length >= (parts === rings ? 10 : 4)); // a smaller ring is an islet under 10 km
};

const world = {
  far: await layer("ne_50m_land", rings, 150), // the land when the whole world shows: few points, so it moves well
  land: await layer("ne_10m_land", rings, 14),
  lakes: await layer("ne_10m_lakes", rings, 8, (p) => p.scalerank <= 3),
  // Disputed lines are left out: the map takes no side, so some borders have a gap.
  countries: await layer("ne_50m_admin_0_boundary_lines_land", lines, 2, (p) =>
    /^International boundary/i.test(p.FEATURECLA ?? p.featurecla),
  ),
  states: await layer("ne_50m_admin_1_states_provinces_lines", lines, 2),
};

// GeoNames gives a number to each Canadian province: here are their usual codes.
const CANADA = "01 AB 02 BC 03 MB 04 NB 05 NL 07 NS 08 ON 09 PE 10 QC 11 SK 12 YT 13 NT 14 NU".split(" ");
const region = ({ country, adminCode }) =>
  country === "US" ? `US-${adminCode}` : country === "CA" ? `CA-${CANADA[CANADA.indexOf(adminCode) + 1]}` : country;

// The largest first: a name that many cities share means the largest one, unless the user names a region.
const cities = createRequire(`${process.argv[2]}/`)("all-the-cities")
  .filter((c) => c.population >= (c.country === "US" ? 5000 : 30000) && !/[(/]/.test(c.name)) // no city districts
  .sort((a, b) => b.population - a.population)
  .map((c) => [c.name, ...project(c.loc.coordinates).map(Math.round), region(c)]);

const out = new URL("../src/map/", import.meta.url);
mkdirSync(out, { recursive: true });
writeFileSync(new URL("world.json", out), JSON.stringify(world));
writeFileSync(new URL("cities.json", out), JSON.stringify(cities).replaceAll("],[", "],\n["));
