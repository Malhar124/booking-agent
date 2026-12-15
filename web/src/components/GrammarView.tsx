import { useEffect, useRef, useState } from "react";
import type { PathName, TokenEvent } from "@/api/client";
import { cn } from "@/lib/utils";

const fmt = new Intl.NumberFormat("en-US");
/** Two significant digits below 1 ms, so a 0.004 ms mask does not read as 0.00. */
const maskMs = (v: number) => (v >= 1 ? v.toFixed(1) : v.toPrecision(2));

/** Bar height: log share of the vocabulary the grammar allowed (1 token -> 0, all -> 1). */
export function aperture(allowed: number, vocab: number): number {
  if (vocab <= 1 || allowed <= 1) return 0;
  return Math.min(1, Math.log(allowed) / Math.log(vocab));
}

/** Makes whitespace in a token visible. An empty text is a partial UTF-8 character. */
function shown(text: string): string {
  return text === "" ? "…" : text.replace(/ /g, "·").replace(/\n/g, "↵").replace(/\t/g, "⇥");
}

function median(values: number[]): number {
  const s = [...values].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? (s[mid] ?? 0) : ((s[mid - 1] ?? 0) + (s[mid] ?? 0)) / 2;
}

function describe(t: TokenEvent, i: number, n: number): string {
  const share = ((t.allowed / t.vocab) * 100).toPrecision(2);
  return `Token ${i + 1} of ${n}: "${t.text}". ${fmt.format(t.allowed)} of ${fmt.format(t.vocab)} tokens allowed (${share}%). Mask built in ${maskMs(t.mask_ms)} ms.`;
}

const EMPTY: Record<PathName | "idle", string> = {
  idle: "Generate with Route set to Local, or with the cloud down, to watch the grammar narrow the vocabulary at each token.",
  cloud: "The cloud answered, so no grammar mask ran. Set Route to Local to watch the mask.",
  cache: "The cache answered, so no grammar mask ran. Turn off the cache and set Route to Local to watch the mask.",
  local: "Waiting for the first token.",
};

interface Props {
  tokens: TokenEvent[];
  path: PathName | null;
  running: boolean;
}

/** The decode as a skyline: one column per token, bar height = how open the grammar was. */
export function GrammarView({ tokens, path, running }: Props) {
  const [picked, setPicked] = useState<number | null>(null);
  const [overflows, setOverflows] = useState(false);
  const strip = useRef<HTMLOListElement>(null);
  const selected = picked ?? tokens.length - 1; // follow the stream until the user picks a step
  const vocab = tokens[0]?.vocab ?? 0;

  useEffect(() => {
    const el = strip.current;
    if (!el) return;
    if (picked === null) el.scrollLeft = el.scrollWidth;
    setOverflows(el.scrollWidth > el.clientWidth);
  }, [tokens.length, picked]);

  const ticks = [1, 100, 10_000].filter((v) => v < vocab).map((v) => ({ v, at: aperture(v, vocab) }));
  const current = tokens[selected];

  return (
    <section aria-labelledby="grammar-heading" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="grammar-heading" className="text-lg font-bold">
          Grammar mask
        </h2>
        {tokens.length > 0 && (
          <p className="text-sm text-muted-foreground">
            {tokens.length} {tokens.length === 1 ? "token" : "tokens"}. Median{" "}
            {fmt.format(median(tokens.map((t) => t.allowed)))} of {fmt.format(vocab)} allowed. Mask p50{" "}
            {maskMs(median(tokens.map((t) => t.mask_ms)))} ms.
          </p>
        )}
      </div>

      {tokens.length === 0 ? (
        <p className="rounded-md border border-dashed bg-card px-4 py-10 text-center text-sm text-muted-foreground">
          {running && !path ? "Routing the request." : EMPTY[path ?? "idle"]}
        </p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            Bar height is the share of the vocabulary the grammar allowed at that token, on a log scale. A flat mark
            means only one token fit.{overflows && " Scroll the strip sideways to see every token."}
          </p>
          <div className="flex rounded-md border bg-card p-3">
            <div aria-hidden className="relative h-32 w-14 shrink-0 text-right text-xs text-muted-foreground">
              <span className="absolute top-0 right-2 -translate-y-1/2">all</span>
              {ticks.map(({ v, at }) => (
                <span key={v} className="absolute right-2 translate-y-1/2" style={{ bottom: `${at * 100}%` }}>
                  {fmt.format(v)}
                </span>
              ))}
            </div>
            <div className="relative min-w-0 flex-1">
              <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-32">
                {[1, ...ticks.map((t) => t.at)].map((at) => (
                  <div
                    key={at}
                    className="absolute inset-x-0 border-t border-border"
                    style={{ bottom: `${at * 100}%` }}
                  />
                ))}
              </div>
              <ol ref={strip} aria-label="Decode steps" className="relative flex overflow-x-auto pb-1">
                {tokens.map((t, i) => {
                  const forced = t.allowed <= 1;
                  return (
                    <li key={i} className="shrink-0">
                      <button
                        type="button"
                        aria-pressed={i === selected}
                        aria-label={describe(t, i, tokens.length)}
                        onClick={() => setPicked(i)}
                        className="group flex min-w-5 flex-col items-stretch rounded-sm px-px focus-visible:outline-offset-0"
                      >
                        <span className="relative h-32">
                          <span
                            className={cn(
                              "absolute inset-x-px bottom-0 origin-bottom animate-grow rounded-t-[3px] motion-reduce:animate-none",
                              i === selected ? "bg-foreground" : "bg-foreground/45 group-hover:bg-foreground/70",
                            )}
                            style={{ height: `${aperture(t.allowed, t.vocab) * 100}%` }}
                          />
                          {forced && (
                            <span className="absolute inset-x-px bottom-0 h-1 rounded-t-[3px] bg-path-local" />
                          )}
                        </span>
                        <span
                          className={cn(
                            "mt-1 whitespace-pre px-0.5 font-mono text-xs",
                            i === selected ? "font-bold" : "text-muted-foreground",
                          )}
                        >
                          {shown(t.text)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </div>
          </div>
        </>
      )}

      {current && (
        <p role="status" className="text-sm">
          {describe(current, selected, tokens.length)}
          {current.allowed <= 1 && " Forced: only one token fits the grammar here."}
        </p>
      )}
    </section>
  );
}
