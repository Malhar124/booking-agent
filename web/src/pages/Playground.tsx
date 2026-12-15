import { CircleCheck, CircleX } from "lucide-react";
import { type FormEvent, Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  type GenerateRequest,
  type GenerateResponse,
  type PathEvent,
  type StreamEvent,
  type TokenEvent,
  streamGenerate,
} from "@/api/client";
import { GrammarView } from "@/components/GrammarView";
import { PathBadge, reasonSentence } from "@/components/PathBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { msText } from "@/lib/format";

const SchemaEditor = lazy(() => import("@/components/SchemaEditor"));

const EXAMPLE_PROMPT = "Extract the order: 2 blue shirts, size M, deliver to Pune.";
const EXAMPLE_SCHEMA = JSON.stringify(
  {
    type: "object",
    properties: {
      item: { type: "string" },
      quantity: { type: "integer" },
      size: { enum: ["S", "M", "L", "XL"] },
      city: { type: "string" },
    },
    required: ["item", "quantity", "size", "city"],
  },
  null,
  2,
);

const ROUTES = ["auto", "cloud", "local", "cache"] as const;
type Route = (typeof ROUTES)[number];

interface Run {
  id: number;
  status: "running" | "done" | "error";
  path: PathEvent | null;
  tokens: TokenEvent[];
  result: GenerateResponse | null;
  error: { code: string; message: string } | null;
}

function apply(run: Run, e: StreamEvent): Run {
  switch (e.event) {
    case "path":
      return { ...run, path: e.data };
    case "token":
      return { ...run, tokens: [...run.tokens, e.data] };
    case "done":
      return { ...run, status: "done", result: e.data };
    case "error":
      return { ...run, status: "error", error: e.data };
  }
}

function parseSchema(text: string): { schema: Record<string, unknown> } | { error: string } {
  try {
    const v: unknown = JSON.parse(text);
    if (v && typeof v === "object" && !Array.isArray(v)) return { schema: v as Record<string, unknown> };
    return { error: "The schema must be a JSON object." };
  } catch (e) {
    return { error: `The schema is not valid JSON: ${(e as Error).message}` };
  }
}

export function Playground() {
  const [prompt, setPrompt] = useState(EXAMPLE_PROMPT);
  const [schemaText, setSchemaText] = useState(EXAMPLE_SCHEMA);
  const [maxTokens, setMaxTokens] = useState(256);
  const [temperature, setTemperature] = useState(0);
  const [route, setRoute] = useState<Route>("auto");
  const [useCache, setUseCache] = useState(true);
  const [run, setRun] = useState<Run | null>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);

  const parsed = useMemo(() => parseSchema(schemaText), [schemaText]);
  const optionsError =
    !Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens > 4096
      ? "Max tokens must be a whole number from 1 to 4096."
      : !(temperature >= 0 && temperature <= 2)
        ? "Temperature must be from 0 to 2."
        : null;
  const running = run?.status === "running";

  async function generate(ev: FormEvent) {
    ev.preventDefault();
    if (!("schema" in parsed) || optionsError || !prompt.trim()) return;
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    const id = Date.now();
    const update = (f: (r: Run) => Run) => setRun((r) => (r && r.id === id ? f(r) : r));
    const fail = (code: string, message: string) =>
      update((r) => (r.status === "running" ? { ...r, status: "error", error: { code, message } } : r));
    setRun({ id, status: "running", path: null, tokens: [], result: null, error: null });
    const req: GenerateRequest = {
      prompt,
      schema: parsed.schema,
      options: {
        max_tokens: maxTokens,
        temperature,
        use_cache: useCache,
        force_path: route === "auto" ? null : route,
        cloud: true,
      },
    };
    try {
      for await (const e of streamGenerate(req, ctrl.signal)) update((r) => apply(r, e));
      fail("stream_ended", "The stream ended before an answer arrived.");
    } catch (e) {
      if (ctrl.signal.aborted) fail("stopped", "You stopped the request.");
      else if (e instanceof ApiError) fail(e.code, e.message);
      else fail("unreachable", "The gateway is not reachable. Start it with make dev.");
    }
  }

  const result = run?.result;
  return (
    <div className="grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
      <form onSubmit={generate} className="space-y-5" aria-labelledby="page-heading" noValidate>
        <h1 id="page-heading" className="text-2xl font-bold">
          Playground
        </h1>
        <div className="space-y-2">
          <Label htmlFor="prompt">Prompt</Label>
          <Textarea
            id="prompt"
            rows={4}
            maxLength={20_000}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
          />
        </div>
        <div className="space-y-2">
          <span className="text-sm font-medium">Schema</span>
          <Suspense fallback={<div aria-busy="true" className="h-72 animate-pulse rounded-md border bg-card" />}>
            <SchemaEditor value={schemaText} onChange={setSchemaText} />
          </Suspense>
          {"error" in parsed && <p className="text-sm text-destructive">{parsed.error}</p>}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <Label htmlFor="max-tokens">Max tokens</Label>
            <Input
              id="max-tokens"
              type="number"
              min={1}
              max={4096}
              value={Number.isNaN(maxTokens) ? "" : maxTokens}
              onChange={(e) => setMaxTokens(e.target.valueAsNumber)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="temperature">Temperature</Label>
            <Input
              id="temperature"
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={Number.isNaN(temperature) ? "" : temperature}
              onChange={(e) => setTemperature(e.target.valueAsNumber)}
            />
          </div>
        </div>
        {optionsError && <p className="text-sm text-destructive">{optionsError}</p>}
        <div className="space-y-2">
          <span id="route-label" className="text-sm font-medium">
            Route
          </span>
          <ToggleGroup
            type="single"
            variant="outline"
            aria-labelledby="route-label"
            value={route}
            onValueChange={(v) => v && setRoute(v as Route)}
          >
            {ROUTES.map((r) => (
              <ToggleGroupItem key={r} value={r} className="capitalize">
                {r}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <p className="text-sm text-muted-foreground">Auto tries the cache, then the cloud, then the local model.</p>
        </div>
        <div className="flex items-center gap-3">
          <Switch id="use-cache" checked={useCache} onCheckedChange={setUseCache} />
          <Label htmlFor="use-cache">Use the cache</Label>
        </div>
        <div className="flex gap-3">
          <Button type="submit" disabled={running || "error" in parsed || !!optionsError || !prompt.trim()}>
            {running ? "Generating" : "Generate"}
          </Button>
          {running && (
            <Button type="button" variant="outline" onClick={() => abort.current?.abort()}>
              Stop
            </Button>
          )}
        </div>
      </form>

      <div className="min-w-0 space-y-8">
        <section aria-labelledby="answer-heading" className="space-y-2">
          <h2 id="answer-heading" className="text-lg font-bold">
            Answer
          </h2>
          {!run ? (
            <p className="text-sm text-muted-foreground">
              No request yet. Edit the prompt or schema, then select Generate.
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-3">
                {run.path ? (
                  <PathBadge path={run.path.path} />
                ) : (
                  <span className="text-sm text-muted-foreground">Routing</span>
                )}
                {run.path?.reason && <span className="text-sm">{reasonSentence(run.path.reason)}</span>}
              </div>
              {result && (
                <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
                  {(
                    [
                      ["Latency", msText(result.latency_ms)],
                      ["First token", result.ttft_ms != null ? msText(result.ttft_ms) : null],
                      ["Tokens", result.tokens],
                      ["Failover", result.failover_ms != null ? msText(result.failover_ms) : null],
                      ["Similarity", result.similarity],
                    ] as const
                  ).map(([k, v]) =>
                    v == null ? null : (
                      <div key={k} className="flex gap-1.5">
                        <dt className="text-muted-foreground">{k}</dt>
                        <dd className="font-semibold">{v}</dd>
                      </div>
                    ),
                  )}
                </dl>
              )}
            </>
          )}
        </section>

        <GrammarView key={run?.id ?? 0} tokens={run?.tokens ?? []} path={run?.path?.path ?? null} running={running} />

        <section aria-labelledby="output-heading" className="space-y-2">
          <h2 id="output-heading" className="text-lg font-bold">
            Output
          </h2>
          {result && (
            <>
              <p className="flex items-center gap-1.5 text-sm font-semibold">
                {result.valid ? (
                  <CircleCheck aria-hidden className="size-4" />
                ) : (
                  <CircleX aria-hidden className="size-4" />
                )}
                {result.valid ? "Valid against the schema" : "Not valid against the schema"}
              </p>
              <pre className="overflow-x-auto rounded-md border bg-card p-4 font-mono text-sm">
                {JSON.stringify(result.output, null, 2)}
              </pre>
            </>
          )}
          {run?.error && (
            <div role="alert" className="space-y-1 rounded-md border border-destructive/40 bg-card p-4 text-sm">
              <p className="font-semibold text-destructive">No answer</p>
              <p>{run.error.message}</p>
              <p className="font-mono text-xs text-muted-foreground">{run.error.code}</p>
            </div>
          )}
          {!result && !run?.error && <p className="text-sm text-muted-foreground">The JSON answer appears here.</p>}
        </section>
      </div>
    </div>
  );
}
