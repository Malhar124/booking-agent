import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ApiError, type BenchSummary, api } from "@/api/client";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { msText, pct } from "@/lib/format";

// Charts here are ink only: color in this app means a path, and these series are not paths.
const INK = "var(--ink)";
const GRAPHITE = "var(--graphite)";
const AXIS = { stroke: "var(--rule)", tick: { fill: "var(--graphite)", fontSize: 12 } };
const share = (v: number) => `${Math.round(v * 100)}%`;

function Grammar({ rows }: { rows: BenchSummary["grammar"] }) {
  return (
    <section aria-labelledby="grammar-heading" className="space-y-4">
      <h2 id="grammar-heading" className="text-lg font-bold">
        Grammar engine (H1, H2)
      </h2>
      <p className="max-w-prose text-sm text-muted-foreground">
        Share of outputs that are valid JSON and match the schema, for each decoding condition.
      </p>
      <div className="h-64" role="img" aria-label="Valid rate by condition. The table below has the values.">
        <ResponsiveContainer>
          <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--rule)" />
            <XAxis dataKey="condition" {...AXIS} />
            <YAxis domain={[0, 1]} tickFormatter={share} {...AXIS} width={44} />
            <Tooltip formatter={(v) => pct(Number(v))} cursor={{ fill: "var(--wash)" }} />
            <Bar dataKey="valid_rate" name="Valid rate" fill={INK} radius={[4, 4, 0, 0]} maxBarSize={56} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="rounded-md border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Condition</TableHead>
              <TableHead className="text-right">Runs</TableHead>
              <TableHead className="text-right">Valid rate</TableHead>
              <TableHead className="text-right">Tokens/s</TableHead>
              <TableHead className="text-right">Mask p50</TableHead>
              <TableHead className="text-right">Mask p99</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.condition}>
                <TableCell>{r.condition}</TableCell>
                <TableCell className="text-right">{r.runs}</TableCell>
                <TableCell className="text-right">{pct(r.valid_rate)}</TableCell>
                <TableCell className="text-right">{r.tok_s == null ? "n/a" : r.tok_s.toFixed(1)}</TableCell>
                <TableCell className="text-right">{msText(r.mask_ms_p50)}</TableCell>
                <TableCell className="text-right">{msText(r.mask_ms_p99)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function Cache({ c }: { c: NonNullable<BenchSummary["cache"]> }) {
  return (
    <section aria-labelledby="cache-heading" className="space-y-4">
      <h2 id="cache-heading" className="text-lg font-bold">
        Semantic cache (H3)
      </h2>
      <p className="max-w-prose text-sm text-muted-foreground">
        {c.chosen_threshold == null
          ? "No similarity threshold kept false hits under 1% while still hitting, so the cache runs in exact mode by default."
          : `The lowest threshold with false hits under 1% is ${c.chosen_threshold}.`}{" "}
        Lookup p99: {msText(c.lookup_exact_ms.p99)} in exact mode, {msText(c.lookup_semantic_ms.p99)} with embedding.
      </p>
      <div
        className="h-72"
        role="img"
        aria-label="Hit rate and false-hit rate by threshold. The table below has the values."
      >
        <ResponsiveContainer>
          <LineChart data={c.sweep} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--rule)" />
            <XAxis dataKey="threshold" {...AXIS} />
            <YAxis domain={[0, 1]} tickFormatter={share} {...AXIS} width={44} />
            <Tooltip formatter={(v) => pct(Number(v))} />
            <Legend />
            <Line dataKey="hit_rate" name="Hit rate (paraphrases)" stroke={INK} strokeWidth={2} dot={{ r: 4 }} />
            <Line
              dataKey="false_hit_rate"
              name="False-hit rate"
              stroke={GRAPHITE}
              strokeWidth={2}
              strokeDasharray="6 4"
              dot={{ r: 4 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">Show the values</summary>
        <div className="mt-2 rounded-md border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Threshold</TableHead>
                <TableHead className="text-right">Hit rate</TableHead>
                <TableHead className="text-right">False-hit rate</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {c.sweep.map((p) => (
                <TableRow key={p.threshold}>
                  <TableCell>{p.threshold}</TableCell>
                  <TableCell className="text-right">{pct(p.hit_rate)}</TableCell>
                  <TableCell className="text-right">{pct(p.false_hit_rate)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </details>
    </section>
  );
}

function Failover({ rows }: { rows: BenchSummary["failover"] }) {
  return (
    <section aria-labelledby="failover-heading" className="space-y-4">
      <h2 id="failover-heading" className="text-lg font-bold">
        Failover (H4)
      </h2>
      <p className="max-w-prose text-sm text-muted-foreground">
        Measured with the fake worker, so failover is the time the gateway needs to switch to the local path. With the
        real model, the first local token also waits for the model, about 0.6 to 0.9 seconds on this Mac.
      </p>
      <div className="rounded-md border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Failure</TableHead>
              <TableHead className="text-right">Rate</TableHead>
              <TableHead className="text-right">Requests</TableHead>
              <TableHead className="text-right">Valid rate</TableHead>
              <TableHead className="text-right">Answered locally</TableHead>
              <TableHead className="text-right">Failover p50</TableHead>
              <TableHead className="text-right">Failover p99</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={`${r.failure_type}-${r.failure_rate}`}>
                <TableCell>{r.failure_type}</TableCell>
                <TableCell className="text-right">{share(r.failure_rate)}</TableCell>
                <TableCell className="text-right">{r.requests}</TableCell>
                <TableCell className="text-right">{pct(r.valid_rate)}</TableCell>
                <TableCell className="text-right">{pct(r.local_share)}</TableCell>
                <TableCell className="text-right">{msText(r.failover_ms_p50)}</TableCell>
                <TableCell className="text-right">{msText(r.failover_ms_p99)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

export default function Benchmarks() {
  const bench = useQuery({ queryKey: ["bench"], queryFn: api.bench, retry: false });
  const missing = bench.error instanceof ApiError && bench.error.code === "bench_missing";
  const b = bench.data;
  return (
    <div className="space-y-12">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold">Benchmarks</h1>
        {b && (
          <p className="text-sm text-muted-foreground">
            Measured {new Date(b.generated_at).toLocaleString()} on {b.machine}.
          </p>
        )}
      </div>
      {missing && (
        <p className="text-sm text-muted-foreground">No results yet. Run make bench, then reload this page.</p>
      )}
      {bench.isError && !missing && (
        <p role="alert" className="text-sm text-destructive">
          {bench.error.message}
        </p>
      )}
      {b && (
        <>
          {b.grammar.length > 0 && <Grammar rows={b.grammar} />}
          {b.cache && <Cache c={b.cache} />}
          {b.failover.length > 0 && <Failover rows={b.failover} />}
        </>
      )}
    </div>
  );
}
