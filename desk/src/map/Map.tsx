import { type RefObject, useEffect, useRef, useState } from "react";
import type { Domain, Fields } from "../api";
import { Atlas, type Shapes } from "./atlas";
import citiesUrl from "./cities.json?url";
import { type Box, type CityRow, type Place, findCity } from "./geo";
import worldUrl from "./world.json?url";

/** The cities of a request, in the order of the trip. */
export function citiesOf(domain: Domain | null, f: Fields): string[] {
  const names = domain === "flight" ? [f.origin_city, f.destination_city] : domain ? [f.destination] : [];
  return names.filter((n): n is string => Boolean(n) && n !== "dontcare");
}

/** What the panel leaves free: the part beside it, or on a phone the part above it. */
function freeBox(panel: DOMRect): Box {
  const beside = innerWidth - panel.right;
  if (beside > innerWidth * 0.3) return { x: panel.right, y: 0, w: beside, h: innerHeight };
  return { x: 0, y: 0, w: innerWidth, h: Math.max(panel.top, 80) };
}

const load = async <T,>(url: string) => (await (await fetch(url)).json()) as T;

/** The trip on a map. It flies to the cities as the agent reads them, and a plane flies while it searches. */
export function WorldMap(props: {
  domain: Domain | null;
  known: Fields;
  searching: boolean;
  panel: RefObject<HTMLElement | null>;
}) {
  const { domain, known, searching, panel } = props;
  const base = useRef<HTMLCanvasElement>(null);
  const top = useRef<HTMLCanvasElement>(null);
  const [map, setMap] = useState<{ atlas: Atlas; cities: CityRow[] } | null>(null);
  const names = citiesOf(domain, known);
  const back = domain === "flight" && Boolean(known.return_date);

  useEffect(() => {
    const [a, b] = [base.current?.getContext("2d"), top.current?.getContext("2d")];
    const beside = panel.current; // kept here: at a logout the ref is empty before the observer stops
    if (!a || !b || !beside) return; // jsdom has no canvas
    let atlas: Atlas | undefined;
    const size = () => atlas?.resize(innerWidth, innerHeight, freeBox(beside.getBoundingClientRect()));
    const watch = new ResizeObserver(size);
    const css = getComputedStyle(document.documentElement);
    const tone = {
      blue: css.getPropertyValue("--color-blue"),
      white: css.getPropertyValue("--color-white"),
      font: `700 18px ${css.getPropertyValue("--font-sans")}`,
    };
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let gone = false;
    // With no map the panel still works, so a failed load shows only the blue ground.
    void Promise.all([load<Shapes>(worldUrl), load<CityRow[]>(citiesUrl), document.fonts.load(tone.font)]).then(
      ([shapes, cities]) => {
        if (gone) return;
        atlas = new Atlas(a, b, shapes, tone, still);
        watch.observe(beside);
        watch.observe(document.documentElement);
        setMap({ atlas, cities });
      },
      () => undefined,
    );
    return () => {
      gone = true;
      watch.disconnect();
      atlas?.stop();
    };
  }, [panel]);

  const key = names.join("|");
  useEffect(() => {
    if (!map) return;
    const places = key.split("|").map((n) => findCity(map.cities, n));
    map.atlas.show({ places: places.filter((p): p is Place => p !== null), back });
  }, [map, key, back]);
  useEffect(() => map?.atlas.search(searching), [map, searching]);

  return (
    <div
      role="img"
      aria-label={names.length ? `Map: ${names.join(" to ")}` : "Map of the world"}
      className="fixed inset-0"
    >
      <canvas ref={base} className="absolute size-full" />
      <canvas ref={top} className="absolute size-full" />
    </div>
  );
}
