import {
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
  useEffect,
  useRef,
  useState,
} from "react";

// The names in the local storage, and with "--" in the style of the panel (ui.tsx), which has the
// size of the design and the limits.
const HEIGHT = "bookingdesk-height";
const WIDTH = "bookingdesk-width";
const MOST = 9999; // px, more than any screen: as large as the limits allow, also on a larger screen
const STEP = 32; // px, for one press of an arrow key
const STILL = 4; // px, a finger that moves less than this has pressed, not dragged

/** The size that the user gave the panel on an earlier visit, as a style. */
export function keptSize(): CSSProperties {
  const sizes = [HEIGHT, WIDTH].map((name) => [name, Number(localStorage.getItem(name))] as const);
  return Object.fromEntries(sizes.filter(([, px]) => px > 0).map(([name, px]) => [`--${name}`, `${px}px`]));
}

/** What the user holds to change the size of the panel: its top on a phone, its right side on a
 *  desktop. A press with no drag gives the largest size, then the size of the design. */
export function Grip({ panel }: { panel: RefObject<HTMLDivElement | null> }) {
  const grip = useRef<HTMLDivElement>(null);
  const held = useRef<{ name: string; size: number; px: number; x: number; y: number; moved: boolean } | null>(null);
  const [now, setNow] = useState({ wide: false, percent: 0 }); // for a screen reader

  function read() {
    const [own, box] = [grip.current!, panel.current!].map((e) => e.getBoundingClientRect()) as [DOMRect, DOMRect];
    return own.height > own.width // a grip that stands is at the side
      ? { name: WIDTH, size: box.width, of: innerWidth }
      : { name: HEIGHT, size: box.height, of: innerHeight };
  }
  function tell() {
    const { name, size, of } = read();
    setNow({ wide: name === WIDTH, percent: Math.round((100 * size) / of) });
  }
  useEffect(tell, []);

  /** Direct, and not a state of React: this runs for each move of the finger. */
  function put(name: string, px: number | null) {
    if (px === null) panel.current!.style.removeProperty(`--${name}`);
    else panel.current!.style.setProperty(`--${name}`, `${Math.max(1, Math.round(px))}px`);
  }
  function keep(name: string, px: number | null) {
    put(name, px);
    const { size } = read();
    if (px === null) localStorage.removeItem(name);
    else localStorage.setItem(name, String(px > size + 1 ? MOST : Math.round(size)));
    tell();
  }
  function press() {
    const { name, size, of } = read();
    keep(name, MOST);
    if (read().size !== size) return;
    keep(name, null);
    if (read().size === size) keep(name, of / 2); // a low screen: the size of the design is the largest
  }

  function down(e: PointerEvent) {
    if (e.button || held.current) return;
    grip.current!.setPointerCapture(e.pointerId);
    const { name, size } = read();
    held.current = { name, size, px: size, x: e.clientX, y: e.clientY, moved: false };
  }
  function move(e: PointerEvent) {
    const h = held.current;
    if (!h) return;
    const by = h.name === WIDTH ? e.clientX - h.x : h.y - e.clientY;
    h.moved ||= Math.abs(by) > STILL;
    if (h.moved) put(h.name, (h.px = h.size + by));
  }
  function up(e: PointerEvent) {
    const h = held.current;
    held.current = null;
    if (h?.moved) keep(h.name, h.px);
    else if (h && e.type === "pointerup") press();
  }
  function onKey(e: KeyboardEvent) {
    const { name, size } = read();
    if (e.key === "ArrowUp" || e.key === "ArrowRight") keep(name, size + STEP);
    else if (e.key === "ArrowDown" || e.key === "ArrowLeft") keep(name, size - STEP);
    else if (e.key === "Enter") press();
    else return;
    e.preventDefault(); // no scroll
  }

  return (
    <div
      ref={grip}
      role="separator"
      tabIndex={0}
      aria-label="Size of this window"
      aria-orientation={now.wide ? "vertical" : "horizontal"}
      aria-valuenow={now.percent}
      aria-valuetext={`${now.percent}% of the screen`}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onMouseDown={(e) => e.preventDefault()} // the cursor stays in the message box
      onFocus={tell} // another page can have another size
      onKeyDown={onKey}
      className="group absolute inset-x-0 -top-5 h-22 cursor-ns-resize touch-none outline-none select-none lg:inset-y-0 lg:right-auto lg:left-full lg:h-auto lg:w-6 lg:cursor-ew-resize lg:pointer-coarse:w-key"
    >
      <span className="absolute top-7 left-1/2 h-1 w-10 -translate-x-1/2 rounded-full bg-white outline-offset-2 outline-white group-focus-visible:outline-3 lg:hidden" />
      {/* On the map, which is blue and white: a blue tab with a white line, so it shows on both. */}
      <span className="absolute top-1/2 left-0 hidden h-key w-5 -translate-y-1/2 place-items-center rounded-r-key border-y-2 border-r-2 border-white bg-blue outline-blue group-hover:shadow-[inset_0_0_0_2px_var(--color-white)] group-focus-visible:bg-white group-focus-visible:outline-3 group-active:bg-white lg:grid">
        <span className="h-5 w-1 rounded-full bg-white group-focus-visible:bg-blue group-active:bg-blue" />
      </span>
    </div>
  );
}
