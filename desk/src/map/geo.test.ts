import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { citiesOf } from "./Map";
import { type CityRow, SIZE, findCity, fit, flight, home, shortWay } from "./geo";

const rows = JSON.parse(readFileSync(join(import.meta.dirname, "cities.json"), "utf8")) as CityRow[];
/** Map units to degrees, to check a place against an atlas. */
const degrees = (p: { x: number; y: number } | null) =>
  p && [
    Math.round((Math.atan(Math.sinh(Math.PI * (1 - (2 * p.y) / SIZE))) * 180) / Math.PI),
    Math.round((p.x / SIZE - 0.5) * 360) + 0, // + 0: no -0
  ];

describe("findCity", () => {
  it("finds cities as people write them", () => {
    expect(degrees(findCity(rows, "New York"))).toEqual([41, -74]);
    expect(degrees(findCity(rows, "nyc"))).toEqual([41, -74]);
    expect(degrees(findCity(rows, "Washington"))).toEqual([39, -77]); // the capital, not a small Washington
    expect(degrees(findCity(rows, "London, England"))).toEqual([52, 0]);
    expect(degrees(findCity(rows, "zurich"))).toEqual([47, 9]); // Zürich
    expect(degrees(findCity(rows, "Goa"))).toEqual([15, 74]); // Panaji
    expect(degrees(findCity(rows, "Prayagraj"))).toEqual([25, 82]);
  });

  it("takes the largest city of a shared name, or the one in the state given", () => {
    expect(degrees(findCity(rows, "Portland"))).toEqual([46, -123]);
    expect(degrees(findCity(rows, "Portland, ME"))).toEqual([44, -70]);
  });

  it("takes the city in the state or country that the user gives", () => {
    expect(degrees(findCity(rows, "Portland, Maine"))).toEqual([44, -70]);
    expect(degrees(findCity(rows, "Portland, Maine, USA"))).toEqual([44, -70]);
    expect(degrees(findCity(rows, "Paris, Texas"))).toEqual([34, -96]);
    expect(degrees(findCity(rows, "London, Ontario"))).toEqual([43, -81]);
    expect(degrees(findCity(rows, "Valencia"))).toEqual([10, -68]); // the one in Venezuela is larger
    expect(degrees(findCity(rows, "Valencia, Spain"))).toEqual([39, 0]);
    expect(degrees(findCity(rows, "Birmingham, UK"))).toEqual([52, -2]);
    expect(degrees(findCity(rows, "Athens, Georgia"))).toEqual([34, -83]);
    expect(degrees(findCity(rows, "Tbilisi, Georgia"))).toEqual([42, 45]);
    expect(degrees(findCity(rows, "New York, NY"))).toEqual([41, -74]);
    expect(degrees(findCity(rows, "Paris, Île-de-France"))).toEqual([49, 2]); // a place it does not know
    expect(findCity(rows, "Paris, Ontario")).toBeNull(); // too small for the map: not the one in France
  });

  it("reads Saint and St. as the same word", () => {
    for (const said of ["Saint Louis", "St. Louis", "St Louis"])
      expect(degrees(findCity(rows, said))).toEqual([39, -90]);
  });

  it("knows the old and short names of cities in India", () => {
    const same = { Bombay: "Mumbai", Bangalore: "Bengaluru", Calcutta: "Kolkata", Madras: "Chennai" };
    for (const [old, now] of Object.entries(same)) {
      expect(findCity(rows, now), now).not.toBeNull();
      expect(degrees(findCity(rows, old)), old).toEqual(degrees(findCity(rows, now)));
    }
  });

  it("knows no place for an unknown name", () => {
    expect(findCity(rows, "Xyzzyville")).toBeNull();
    expect(findCity(rows, "")).toBeNull();
  });
});

describe("citiesOf", () => {
  it("gives the cities that the request has so far", () => {
    expect(citiesOf("flight", { origin_city: "Delhi" })).toEqual(["Delhi"]);
    expect(citiesOf("hotel", { destination: "Goa", city: "Delhi" })).toEqual(["Goa"]);
    expect(citiesOf("hotel", { destination: "dontcare" })).toEqual([]);
    expect(citiesOf(null, {})).toEqual([]);
  });
});

describe("the view", () => {
  const tokyo = { name: "Tokyo", x: 58208, y: 25800 };
  const la = { name: "Los Angeles", x: 11242, y: 26168 };

  it("crosses the Pacific from Tokyo to Los Angeles, not the whole map", () => {
    expect(shortWay(tokyo, la).x).toBe(la.x + SIZE);
    expect(shortWay(la, tokyo).x).toBe(tokyo.x - SIZE);
  });

  it("keeps both cities in the free part of the screen, also on a small phone", () => {
    for (const box of [
      { x: 490, y: 0, w: 950, h: 900 },
      { x: 0, y: 0, w: 320, h: 160 },
    ]) {
      const places = [tokyo, shortWay(tokyo, la)];
      const v = fit(places, box);
      for (const p of places) {
        expect(Math.abs((p.x - v.x) * v.k)).toBeLessThan(box.w / 2);
        expect(Math.abs((p.y - v.y) * v.k)).toBeLessThan(box.h / 2);
      }
    }
  });

  it("opens on the whole of India, on a desktop and on a small phone", () => {
    const ends = ["Srinagar", "Dibrugarh", "Thiruvananthapuram", "Jamnagar"].map((n) => findCity(rows, n)!);
    for (const box of [
      { x: 490, y: 0, w: 950, h: 900 },
      { x: 0, y: 0, w: 320, h: 160 },
    ]) {
      const v = home(box);
      for (const p of ends) {
        expect(Math.abs((p.x - v.x) * v.k)).toBeLessThan(box.w / 2);
        expect(Math.abs((p.y - v.y) * v.k)).toBeLessThan(box.h / 2);
      }
    }
  });

  it("leaves room under the lower city for its name on a route from north to south", () => {
    const places = [findCity(rows, "Delhi")!, findCity(rows, "Goa")!];
    for (const box of [
      { x: 490, y: 0, w: 950, h: 900 },
      { x: 0, y: 0, w: 390, h: 420 },
    ]) {
      const v = fit(places, box);
      const [delhi, goa] = places.map((p) => box.h / 2 + (p.y - v.y) * v.k);
      expect(goa! + 62).toBeLessThan(box.h); // the name ends 62 px under the dot (see atlas.ts)
      expect(delhi! - 62).toBeGreaterThan(0);
    }
  });

  it("flies from one view to the other, and higher in between", () => {
    const [from, to] = [
      { x: 10000, y: 25000, k: 0.5 },
      { x: 50000, y: 28000, k: 0.6 },
    ];
    const { at } = flight(from, to, 900);
    expect(at(0).x).toBeCloseTo(from.x, 3);
    expect(at(0).k).toBeCloseTo(from.k, 6);
    expect(at(0.9999).x).toBeCloseTo(to.x, -1);
    expect(at(0.9999).k).toBeCloseTo(to.k, 2);
    expect(at(0.5).k).toBeLessThan(from.k / 4);
    const still = flight(from, { ...from, k: 1 }, 900); // only a zoom: no division by a distance of 0
    expect(still.at(0.5).k).toBeCloseTo(Math.SQRT1_2, 5);
  });
});
