import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router";
import { api } from "@/api/client";
import { cn } from "@/lib/utils";

const LINKS = [
  ["/", "Playground"],
  ["/chaos", "Chaos"],
  ["/dashboard", "Dashboard"],
  ["/cache", "Cache"],
  ["/benchmarks", "Benchmarks"],
  ["/agent", "BookingDesk"],
] as const;

function Status({ label, value }: { label: string; value: string }) {
  const ok = value === "ok" || value === "closed";
  return (
    <div className="flex gap-1.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className={cn("font-semibold", !ok && "text-destructive")}>{value.replace("_", "-")}</dd>
    </div>
  );
}

export function Shell() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 2000, retry: false });
  const breaker = useQuery({ queryKey: ["breaker"], queryFn: api.breaker, refetchInterval: 2000, retry: false });
  const down = health.isError;
  return (
    <div className="min-h-dvh">
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3">
          <span className="text-lg font-bold">SchemaGate</span>
          <nav aria-label="Main" className="-mx-2 overflow-x-auto">
            <ul className="flex">
              {LINKS.map(([to, label]) => (
                <li key={to}>
                  <NavLink
                    to={to}
                    end
                    className={({ isActive }) =>
                      cn(
                        "block rounded-sm px-2 py-1.5 text-sm whitespace-nowrap",
                        isActive
                          ? "font-bold underline decoration-2 underline-offset-8"
                          : "text-muted-foreground hover:text-foreground",
                      )
                    }
                  >
                    {label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
          <dl aria-label="System status" className="flex flex-wrap gap-x-4 gap-y-1 text-sm lg:ml-auto">
            <Status label="Gateway" value={down ? "down" : health.data ? "ok" : "checking"} />
            <Status label="Worker" value={down ? "unknown" : (health.data?.worker ?? "checking")} />
            <Status label="Cloud" value={down ? "unknown" : (health.data?.mock_cloud ?? "checking")} />
            <Status label="Breaker" value={breaker.data?.state ?? (down ? "unknown" : "checking")} />
          </dl>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}
