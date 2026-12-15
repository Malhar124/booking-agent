import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import { Shell } from "@/components/Shell";
import { Playground } from "@/pages/Playground";
import "./index.css";

// Recharts and the tables stay out of the first load.
const ChaosPage = lazy(() => import("@/pages/Chaos"));
const Dashboard = lazy(() => import("@/pages/Dashboard"));
const CacheExplorer = lazy(() => import("@/pages/CacheExplorer"));
const Benchmarks = lazy(() => import("@/pages/Benchmarks"));
const Chat = lazy(() => import("@/pages/Chat"));

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Suspense fallback={<p className="p-8 text-sm text-muted-foreground">Loading</p>}>
          <Routes>
            <Route element={<Shell />}>
              <Route index element={<Playground />} />
              <Route path="chaos" element={<ChaosPage />} />
              <Route path="dashboard" element={<Dashboard />} />
              <Route path="cache" element={<CacheExplorer />} />
              <Route path="benchmarks" element={<Benchmarks />} />
              <Route path="agent" element={<Chat />} />
              <Route path="*" element={<p className="text-sm">No page here. Use the links above.</p>} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
