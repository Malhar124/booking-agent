import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { type BreakerSnapshot, type Chaos, api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";

const TYPES: [Chaos["failure_type"], string][] = [
  ["503", "503 Service Unavailable"],
  ["429", "429 Too Many Requests"],
  ["timeout", "Timeout (the cloud hangs)"],
  ["invalid_json", "Invalid JSON"],
];
const STATES: [BreakerSnapshot["state"], string][] = [
  ["closed", "Closed"],
  ["open", "Open"],
  ["half_open", "Half-open"],
];

function Breaker({ b }: { b: BreakerSnapshot }) {
  return (
    <div className="space-y-4">
      <ol aria-label="Breaker state" className="flex flex-wrap items-center gap-2 text-sm">
        {STATES.map(([s, label], i) => (
          <li key={s} className="flex items-center gap-2">
            {i > 0 && (
              <span aria-hidden className="text-muted-foreground">
                then
              </span>
            )}
            <span
              aria-current={b.state === s ? "step" : undefined}
              className={cn(
                "rounded-sm border px-3 py-1.5",
                b.state === s
                  ? "border-foreground bg-foreground font-bold text-primary-foreground"
                  : "bg-card text-muted-foreground",
              )}
            >
              {label}
            </span>
          </li>
        ))}
      </ol>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Recent failures</dt>
        <dd>
          {b.recent_failures} of {b.failures} in the last {b.window_s} s
        </dd>
        {b.state === "open" && (
          <>
            <dt className="text-muted-foreground">Probe in</dt>
            <dd>{b.cooldown_remaining_s.toFixed(1)} s</dd>
          </>
        )}
        <dt className="text-muted-foreground">State changes</dt>
        <dd>{b.changes}</dd>
      </dl>
      <p className="max-w-prose text-sm text-muted-foreground">
        After {b.failures} cloud failures in {b.window_s} s the breaker opens, and requests go straight to the local
        model. After {b.cooldown_s} s it lets one probe request through to test the cloud.
      </p>
    </div>
  );
}

export default function ChaosPage() {
  const qc = useQueryClient();
  const chaos = useQuery({ queryKey: ["chaos"], queryFn: api.chaos, retry: false });
  const breaker = useQuery({ queryKey: ["breaker"], queryFn: api.breaker, refetchInterval: 2000, retry: false });
  const [draft, setDraft] = useState<Chaos | null>(null);
  const save = useMutation({
    mutationFn: api.setChaos,
    onSuccess: (c) => {
      qc.setQueryData(["chaos"], c);
      setDraft(null);
    },
  });
  const form = draft ?? chaos.data;
  const edit = (patch: Partial<Chaos>) => form && setDraft({ ...form, ...patch });
  const latencyOk = form
    ? Number.isInteger(form.latency_ms) && form.latency_ms >= 0 && form.latency_ms <= 60_000
    : false;

  function apply(ev: FormEvent) {
    ev.preventDefault();
    if (form && latencyOk) save.mutate(form);
  }

  return (
    <div className="grid gap-x-12 gap-y-10 lg:grid-cols-2">
      <section aria-labelledby="page-heading" className="space-y-5">
        <h1 id="page-heading" className="text-2xl font-bold">
          Chaos
        </h1>
        <p className="max-w-prose text-sm text-muted-foreground">
          Break the mock cloud on purpose, then generate in the Playground to watch the failover.
        </p>
        {chaos.isError && (
          <p role="alert" className="text-sm text-destructive">
            The mock cloud is not reachable. Start it with make dev.
          </p>
        )}
        {form && (
          <form onSubmit={apply} className="max-w-md space-y-5">
            <div className="space-y-2">
              <div className="flex justify-between">
                <Label htmlFor="rate">Failure rate</Label>
                <output htmlFor="rate" className="text-sm font-semibold">
                  {Math.round((form.failure_rate ?? 0) * 100)}%
                </output>
              </div>
              <input
                id="rate"
                type="range"
                min={0}
                max={100}
                step={5}
                value={Math.round((form.failure_rate ?? 0) * 100)}
                onChange={(e) => edit({ failure_rate: e.target.valueAsNumber / 100 })}
                className="w-full accent-foreground"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="latency">Added latency (ms)</Label>
              <Input
                id="latency"
                type="number"
                min={0}
                max={60_000}
                step={50}
                value={Number.isNaN(form.latency_ms) ? "" : form.latency_ms}
                onChange={(e) => edit({ latency_ms: e.target.valueAsNumber })}
              />
              {!latencyOk && (
                <p className="text-sm text-destructive">Latency must be a whole number from 0 to 60,000.</p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="failure-type">Failure type</Label>
              <Select
                value={form.failure_type}
                onValueChange={(v) => edit({ failure_type: v as Chaos["failure_type"] })}
              >
                <SelectTrigger id="failure-type" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TYPES.map(([v, label]) => (
                    <SelectItem key={v} value={v ?? ""}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-wrap gap-3">
              <Button type="submit" disabled={save.isPending || !latencyOk}>
                Apply
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => save.mutate({ failure_rate: 1, latency_ms: 0, failure_type: "503" })}
              >
                Simulate an outage
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => save.mutate({ failure_rate: 0, latency_ms: 0, failure_type: "503" })}
              >
                Restore the cloud
              </Button>
            </div>
            <p aria-live="polite" className="text-sm">
              {save.isError ? (
                <span className="text-destructive">{save.error.message}</span>
              ) : save.isSuccess && !draft ? (
                "Applied."
              ) : (
                ""
              )}
            </p>
          </form>
        )}
      </section>
      <section aria-labelledby="breaker-heading" className="space-y-5">
        <h2 id="breaker-heading" className="text-lg font-bold">
          Circuit breaker
        </h2>
        {breaker.data ? (
          <Breaker b={breaker.data} />
        ) : (
          <p className="text-sm text-muted-foreground">
            {breaker.isError ? "The gateway is not reachable." : "Loading"}
          </p>
        )}
      </section>
    </div>
  );
}
