import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { type PathName, api } from "@/api/client";
import { PathBadge, reasonSentence } from "@/components/PathBadge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { msText, pct, usd } from "@/lib/format";
import { useState } from "react";

const PATHS: PathName[] = ["cache", "cloud", "local"];
const SPANS = ["15m", "1h", "24h"] as const;

export default function Dashboard() {
  const [span, setSpan] = useState<(typeof SPANS)[number]>("1h");
  const metrics = useQuery({ queryKey: ["metrics", span], queryFn: () => api.metrics(span), refetchInterval: 2000 });
  const requests = useQuery({ queryKey: ["requests"], queryFn: () => api.requests(20), refetchInterval: 2000 });
  const m = metrics.data;

  return (
    <div className="space-y-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <div className="flex items-center gap-3">
          <span id="span-label" className="text-sm text-muted-foreground">
            Time window
          </span>
          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            aria-labelledby="span-label"
            value={span}
            onValueChange={(v) => v && setSpan(v as typeof span)}
          >
            {SPANS.map((s) => (
              <ToggleGroupItem key={s} value={s}>
                {s}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
      </div>
      {metrics.isError && (
        <p role="alert" className="text-sm text-destructive">
          The gateway is not reachable.
        </p>
      )}
      {m && (
        <>
          <dl className="grid grid-cols-2 gap-x-8 gap-y-6 sm:grid-cols-3 lg:grid-cols-6">
            {(
              [
                ["Answered", `${m.answered} of ${m.total}`],
                ["Valid rate", pct(m.valid_rate)],
                ["Cache hit rate", pct(m.cache_hit_rate)],
                ["Fell back to local", m.fallbacks],
                ["Cloud cost", usd(m.cost_usd)],
                ["Saved by cache and local", usd(m.cost_saved_usd)],
              ] as const
            ).map(([k, v]) => (
              <div key={k} className="border-l-2 pl-3">
                <dt className="text-sm text-muted-foreground">{k}</dt>
                <dd className="text-2xl font-bold">{v}</dd>
              </div>
            ))}
          </dl>
          <section aria-labelledby="paths-heading" className="space-y-3">
            <h2 id="paths-heading" className="text-lg font-bold">
              By path
            </h2>
            <div className="rounded-md border bg-card">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Path</TableHead>
                    <TableHead className="text-right">Answers</TableHead>
                    <TableHead className="text-right">Valid rate</TableHead>
                    <TableHead className="text-right">p50 latency</TableHead>
                    <TableHead className="text-right">p99 latency</TableHead>
                    <TableHead className="text-right">Tokens/s</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {PATHS.map((p) => {
                    const s = m.paths[p];
                    return (
                      <TableRow key={p}>
                        <TableCell>
                          <PathBadge path={p} />
                        </TableCell>
                        <TableCell className="text-right">{s?.count ?? 0}</TableCell>
                        <TableCell className="text-right">{pct(s?.valid_rate)}</TableCell>
                        <TableCell className="text-right">{msText(s?.p50_ms)}</TableCell>
                        <TableCell className="text-right">{msText(s?.p99_ms)}</TableCell>
                        <TableCell className="text-right">{s?.tokens_per_s ?? "n/a"}</TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
            <p className="max-w-prose text-sm text-muted-foreground">
              False hits cannot be counted live, because that needs a label for each answer. They are measured offline
              on a labelled set: see{" "}
              <Link to="/benchmarks" className="underline">
                Benchmarks
              </Link>
              . In exact mode, the default, a cache hit needs the same prompt text.
            </p>
          </section>
        </>
      )}
      <section aria-labelledby="recent-heading" className="space-y-3">
        <h2 id="recent-heading" className="text-lg font-bold">
          Recent requests
        </h2>
        {requests.data?.length === 0 && (
          <p className="text-sm text-muted-foreground">No requests yet. Generate one in the Playground.</p>
        )}
        {!!requests.data?.length && (
          <div className="rounded-md border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Time</TableHead>
                  <TableHead>Path</TableHead>
                  <TableHead>Result</TableHead>
                  <TableHead className="text-right">Latency</TableHead>
                  <TableHead className="text-right">Tokens</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {requests.data.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell>{new Date(r.ts).toLocaleTimeString()}</TableCell>
                    <TableCell>
                      <PathBadge path={r.path} />
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      {r.error ? (
                        <span className="text-destructive">
                          Failed: <span className="font-mono">{r.error}</span>
                        </span>
                      ) : r.fallback_reason ? (
                        `Valid. ${reasonSentence(r.fallback_reason)}`
                      ) : (
                        "Valid"
                      )}
                    </TableCell>
                    <TableCell className="text-right">{msText(r.latency_ms)}</TableCell>
                    <TableCell className="text-right">{r.tokens ?? "n/a"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>
    </div>
  );
}
