import type { Fields, StepEvent } from "./api";

const fields = (f: Fields) =>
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

const took = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

/** The steps of one turn, closed until asked for: which model read what, who planned, what ran. */
export function Trace({ steps }: { steps: StepEvent[] }) {
  if (steps.length === 0) return null;
  return (
    <details className="group text-sm">
      <summary className="inline-flex min-h-11 items-center text-muted underline decoration-rule decoration-2 underline-offset-4 hover:text-ink">
        How this answer was made
      </summary>
      <ol className="mt-1 ml-1.5 border-l-2 border-rule">
        {steps.map((s, i) => {
          const [label, detail] = describe(s);
          const path = typeof s.path === "string" ? PATHS[s.path] : undefined;
          return (
            <li
              key={i}
              className="relative pb-4 pl-5 before:absolute before:top-1 before:-left-[0.4375rem] before:size-3 before:rounded-full before:border-2 before:border-sky before:bg-ground last:pb-1"
            >
              <p className="flex flex-wrap gap-x-1.5">
                <span className="font-semibold">{label}</span>
                {path && <span className="text-muted">by {path}</span>}
                {typeof s.latency_ms === "number" && <span className="text-muted">in {took(s.latency_ms)}</span>}
              </p>
              <p className="mt-0.5 break-words text-muted">{detail}</p>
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
  if (last.step === "extract") return "Choosing what to do next";
  return /^(Search|Find)/.test(String(last.tool)) ? "Searching" : "Writing the answer";
}
