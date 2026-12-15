import type { Fields, StepEvent } from "@/api/agent";
import type { PathName } from "@/api/client";
import { PathBadge } from "@/components/PathBadge";

export const fields = (f: Fields) =>
  Object.entries(f)
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)
    .join(", ");

const isPath = (p: unknown): p is PathName => p === "cache" || p === "cloud" || p === "local";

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
      if (Array.isArray(s.missing)) return [String(s.intent), `asks for ${s.missing.join(", ")}`];
      if (typeof s.found === "number") return [String(s.intent), `${s.found} found`];
      if (s.error) return [String(s.intent), String(s.error)];
      return [String(s.intent), "waits for your confirm"];
    }
    case "book":
      return ["Booked", String(s.confirmation)];
    default:
      return ["Error", String(s.error)];
  }
}

/** The steps of the last turn: which model read what, who planned, what ran. */
export function AgentTrace({ steps, busy }: { steps: StepEvent[]; busy: boolean }) {
  return (
    <section aria-label="Last turn" className="space-y-3">
      <h2 className="text-lg font-bold">Last turn</h2>
      {steps.length === 0 && !busy ? (
        <p className="text-sm text-muted-foreground">Each step of the next turn shows here.</p>
      ) : (
        <ol className="space-y-2 text-sm" aria-busy={busy}>
          {steps.map((s, i) => {
            const [label, detail] = describe(s);
            return (
              <li key={i} className="rounded-md border bg-card p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{label}</span>
                  {isPath(s.path) && <PathBadge path={s.path} />}
                  {typeof s.latency_ms === "number" && (
                    <span className="text-muted-foreground tabular-nums">{Math.round(s.latency_ms)} ms</span>
                  )}
                </div>
                <p className="mt-1 break-words text-muted-foreground">{detail}</p>
              </li>
            );
          })}
          {busy && <li className="p-3 text-muted-foreground">Working on the next step</li>}
        </ol>
      )}
    </section>
  );
}
