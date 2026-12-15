import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { type CacheGroup, api } from "@/api/client";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

function schemaName(g: CacheGroup): string {
  const s = g.schema as { title?: unknown; properties?: Record<string, unknown> };
  if (typeof s.title === "string") return s.title;
  const keys = Object.keys(s.properties ?? {});
  return keys.length ? `Object with ${keys.slice(0, 4).join(", ")}${keys.length > 4 ? ", ..." : ""}` : "Schema";
}

export default function CacheExplorer() {
  const qc = useQueryClient();
  const cache = useQuery({ queryKey: ["cache"], queryFn: api.cache, refetchInterval: 5000 });
  const refresh = () => qc.invalidateQueries({ queryKey: ["cache"] });
  const remove = useMutation({ mutationFn: api.deleteEntry, onSettled: refresh });
  const clear = useMutation({ mutationFn: api.clearCache, onSettled: refresh });
  const groups = cache.data ?? [];

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-2xl font-bold">Cache</h1>
        {groups.length > 0 && (
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline">Clear the cache</Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Clear the cache?</AlertDialogTitle>
                <AlertDialogDescription>
                  This deletes all {groups.reduce((n, g) => n + g.entries.length, 0)} entries. Later requests go to the
                  cloud or the local model until the cache fills again.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep entries</AlertDialogCancel>
                <AlertDialogAction onClick={() => clear.mutate()}>Clear the cache</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        )}
      </div>
      {cache.isError && (
        <p role="alert" className="text-sm text-destructive">
          The gateway is not reachable.
        </p>
      )}
      {(remove.isError || clear.isError) && (
        <p role="alert" className="text-sm text-destructive">
          {(remove.error ?? clear.error)?.message}
        </p>
      )}
      {cache.isSuccess && groups.length === 0 && (
        <p className="text-sm text-muted-foreground">
          The cache is empty. Each valid answer from the cloud or the local model is stored here.
        </p>
      )}
      {groups.map((g) => (
        <section key={g.schema_hash} aria-labelledby={`g-${g.schema_hash}`} className="space-y-3">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h2 id={`g-${g.schema_hash}`} className="text-lg font-bold">
              {schemaName(g)}
            </h2>
            <span className="text-sm text-muted-foreground">
              {g.entries.length} {g.entries.length === 1 ? "entry" : "entries"}.{" "}
              {g.threshold >= 1 ? "Exact mode: a hit needs the same prompt." : `Semantic threshold ${g.threshold}.`}{" "}
              Schema <span className="font-mono">{g.schema_hash.slice(0, 12)}</span>
            </span>
          </div>
          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">Show the schema</summary>
            <pre className="mt-2 overflow-x-auto rounded-md border bg-card p-3 font-mono text-xs">
              {JSON.stringify(g.schema, null, 2)}
            </pre>
          </details>
          <div className="rounded-md border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Prompt</TableHead>
                  <TableHead>Output</TableHead>
                  <TableHead className="text-right">Hits</TableHead>
                  <TableHead className="text-right">Last similarity</TableHead>
                  <TableHead>Expires</TableHead>
                  <TableHead>
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {g.entries.map((e) => (
                  <TableRow key={e.id}>
                    <TableCell className="max-w-xs truncate" title={e.prompt}>
                      {e.prompt}
                    </TableCell>
                    <TableCell className="max-w-xs truncate font-mono text-xs" title={JSON.stringify(e.output)}>
                      {JSON.stringify(e.output)}
                    </TableCell>
                    <TableCell className="text-right">{e.hits}</TableCell>
                    <TableCell className="text-right">{e.last_similarity?.toFixed(4) ?? "n/a"}</TableCell>
                    <TableCell>{new Date(e.expires_at).toLocaleString()}</TableCell>
                    <TableCell className="text-right">
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`Delete entry ${e.id}`}
                        disabled={remove.isPending}
                        onClick={() => remove.mutate(e.id)}
                      >
                        <Trash2 aria-hidden />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </section>
      ))}
    </div>
  );
}
