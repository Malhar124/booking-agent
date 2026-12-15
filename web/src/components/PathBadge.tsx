import type { PathName } from "@/api/client";
import { cn } from "@/lib/utils";

const DOT: Record<PathName, string> = {
  cache: "bg-path-cache",
  cloud: "bg-path-cloud",
  local: "bg-path-local",
};

/** CACHE / CLOUD / LOCAL. The text names the path; the dot is a second cue, never the only one. */
export function PathBadge({ path, className }: { path: PathName; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-sm border bg-card px-2 py-0.5 font-mono text-xs font-bold",
        className,
      )}
    >
      <span aria-hidden className={cn("size-2 rounded-full", DOT[path])} />
      {path.toUpperCase()}
    </span>
  );
}

const REASONS: Record<string, string> = {
  breaker_open: "the circuit breaker is open",
  forced_local: "the local path was forced",
  cloud_timeout: "the cloud timed out",
  cloud_unreachable: "the cloud was unreachable",
  cloud_invalid_json: "the cloud sent invalid JSON",
  cloud_invalid_output: "the cloud output failed the schema",
};

/** A fallback reason code in words, e.g. cloud_503 -> "the cloud returned 503". */
export function describeReason(reason: string): string {
  const status = /^cloud_(\d{3})$/.exec(reason)?.[1];
  return REASONS[reason] ?? (status ? `the cloud returned ${status}` : reason);
}

/** Why the local path answered, as a sentence. A forced route is a choice, not a fallback. */
export function reasonSentence(reason: string): string {
  return reason === "forced_local"
    ? "The Route setting forced the local path."
    : `Fell back because ${describeReason(reason)}.`;
}
