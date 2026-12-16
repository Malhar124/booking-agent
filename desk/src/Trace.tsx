import type { Fields, StepEvent } from "./api";

const fields = (f: Fields) =>
  Object.entries(f)
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)
    .join(", ");

const PATHS: Record<string, string> = {
  cache: "the cache",
  cloud: "the cloud model",
  local: "the local model",
  rules: "rules",
};

function describe(s: StepEvent): [string, string] {
  switch (s.step) {
    case "route":
      return ["Topic", String(s.domain)];
    case "extract": {
      const kept = fields(s.values as Fields) || "nothing new";
      const dropped = fields(s.dropped as Fields);
      const notes = [
        dropped && `Dropped, not in the message: ${dropped}`,
        Array.isArray(s.cleared) && `Removed: ${s.cleared.join(", ").replaceAll("_", " ")}`,
        s.avoid && `Not wanted: ${fields(s.avoid as Fields)}`,
        s.option && `Other values from the shown option: ${String(s.option)}`,
      ];
      return ["Fields", [kept, ...notes].filter(Boolean).join(". ")];
    }
    case "plan": {
      if (s.change) {
        const who = s.by === "rules" ? "Rules search" : "The local model searches";
        return ["Plan", `${who} again: ${String(s.change)}`];
      }
      if (s.by === "gemma") return ["Plan", "The Gemini API wrote the answer"];
      const why = s.error === "not needed" ? "" : ` (Gemini API: ${String(s.error)})`;
      return ["Plan", `Rules chose ${s.tool ? String(s.tool) : "a fixed answer"}${why}`];
    }
    case "tool": {
      const intent = String(s.intent);
      if (Array.isArray(s.missing)) return [intent, `asks for ${s.missing.join(", ").replaceAll("_", " ")}`];
      if ("handoff" in s) return [intent, s.handoff ? `gives the link to ${String(s.handoff)}` : "no one shown option"];
      if (typeof s.found === "number") {
        const unchecked = Array.isArray(s.unchecked) && `Not checked: ${s.unchecked.join(", ")}`;
        return [intent, [`${s.found} found`, s.note, unchecked].filter(Boolean).join(". ")];
      }
      if (s.error) return [intent, String(s.error)];
      return [intent, "waits for your confirm"];
    }
    case "book":
      return ["Booked", String(s.confirmation)];
    default:
      return ["Error", String(s.error)];
  }
}

const took = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

/** The steps of one turn, closed until asked for: which model read what, who planned, what ran. */
export function Trace({ steps }: { steps: StepEvent[] }) {
  if (steps.length === 0) return null;
  return (
    <details className="text-small">
      <summary className="inline-flex min-h-12 items-center underline underline-offset-4">
        How this answer was made
      </summary>
      <ol className="space-y-2 border-l-2 border-white pl-4">
        {steps.map((s, i) => {
          const [label, detail] = describe(s);
          const path = typeof s.path === "string" ? PATHS[s.path] : undefined;
          return (
            <li key={i}>
              <p className="flex flex-wrap gap-x-1">
                <span>{label}</span>
                {path && <span>by {path}</span>}
                {typeof s.latency_ms === "number" && <span>in {took(s.latency_ms)}</span>}
              </p>
              <p className="break-words">{detail}</p>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

/** What the agent does now, from the last step that finished. */
export function doing(steps: StepEvent[]): string {
  const last = steps.at(-1);
  if (!last) return "Reading your message";
  if (last.step === "route") return "Picking out the details";
  if (!/^(Search|Find)/.test(String(last.tool))) return "Writing the answer";
  return last.change ? `Searching ${String(last.change)}` : "Searching";
}
