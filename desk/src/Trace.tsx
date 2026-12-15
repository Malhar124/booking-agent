import type { Fields, StepEvent } from "./api";

export const fields = (f: Fields) =>
  Object.entries(f)
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)
    .join(", ");

const PATHS: Record<string, string> = { cache: "the cache", cloud: "the cloud model", local: "the local model" };

function describe(s: StepEvent): [string, string] {
  switch (s.step) {
    case "route":
      return ["Topic", String(s.domain)];
    case "extract": {
      const kept = fields(s.values as Fields) || "nothing new";
      const dropped = fields(s.dropped as Fields);
      const option = s.option ? `. Other values from the shown option: ${String(s.option)}` : "";
      return ["Fields", (dropped ? `${kept}. Dropped, not in the message: ${dropped}` : kept) + option];
    }
    case "plan": {
      const who = s.by === "gemma" ? "Gemma" : `Rules (Gemma: ${String(s.error)})`;
      return ["Plan", `${who} chose ${s.tool ? String(s.tool) : "a reply"}`];
    }
    case "tool": {
      const intent = String(s.intent);
      if (Array.isArray(s.missing)) return [intent, `asks for ${s.missing.join(", ").replaceAll("_", " ")}`];
      if ("handoff" in s) return [intent, s.handoff ? `gives the link to ${String(s.handoff)}` : "no one shown option"];
      if (typeof s.found === "number") return [intent, `${s.found} found${s.note ? `. ${String(s.note)}` : ""}`];
      if (s.error) return [intent, String(s.error)];
      return [intent, "waits for your confirm"];
    }
    case "book":
      return ["Booked", String(s.confirmation)];
    default:
      return ["Error", String(s.error)];
  }
}

/** The steps of the last turn: which model read what, who planned, what ran. */
export function Trace({ steps, busy }: { steps: StepEvent[]; busy: boolean }) {
  return (
    <section aria-labelledby="trace-heading" className="space-y-3">
      <h2 id="trace-heading" className="text-lg font-extrabold">
        How this answer was made
      </h2>
      {steps.length === 0 && !busy ? (
        <p className="text-sm text-muted">Each step of your next message shows here.</p>
      ) : (
        <ol className="space-y-2 text-sm" aria-busy={busy}>
          {steps.map((s, i) => {
            const [label, detail] = describe(s);
            const path = typeof s.path === "string" ? PATHS[s.path] : undefined;
            return (
              <li key={i} className="border-l-4 border-ink bg-ticket px-3 py-2">
                <p className="flex flex-wrap gap-x-2">
                  <span className="font-bold">{label}</span>
                  {path && <span className="text-muted">by {path}</span>}
                  {typeof s.latency_ms === "number" && (
                    <span className="text-muted tabular-nums">in {Math.round(s.latency_ms)} ms</span>
                  )}
                </p>
                <p className="mt-0.5 break-words text-muted">{detail}</p>
              </li>
            );
          })}
          {busy && <li className="px-3 py-2 text-muted">Working on the next step</li>}
        </ol>
      )}
    </section>
  );
}
