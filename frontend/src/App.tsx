import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { apiClient } from "@/api/client";
import { SimulatedBanner } from "@/components/SimulatedBanner";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function HomeShell() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ["system-ready"],
    queryFn: async () => {
      const { data: body, error } = await apiClient.GET("/ready");
      if (error || !body) {
        throw new Error("Backend unavailable");
      }
      return body;
    },
  });

  return (
    <main className="mx-auto flex min-h-[calc(100vh-2rem)] max-w-2xl flex-col justify-center px-4 py-10">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-base font-bold text-white">
            F
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">Finora Lite</h1>
            <p className="text-sm text-slate-500">
              Double-Entry Ledger Core &amp; Read-Only AI Finance Assistant
            </p>
          </div>
        </div>

        <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
          <div className="font-medium text-slate-700">Backend Connectivity</div>
          {isLoading && <p className="mt-1 text-slate-500">Checking /ready...</p>}
          {isError && (
            <p className="mt-1 text-rose-600">
              Backend API not running yet. Start with <code>make dev-backend</code>.
            </p>
          )}
          {data && (
            <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
              <div className="rounded-lg bg-white p-2 border border-slate-200">
                <dt className="text-slate-500">Status</dt>
                <dd className="font-semibold text-emerald-700 uppercase">{data.status}</dd>
              </div>
              <div className="rounded-lg bg-white p-2 border border-slate-200">
                <dt className="text-slate-500">PostgreSQL</dt>
                <dd className="font-semibold text-slate-900 uppercase">{data.database}</dd>
              </div>
              <div className="rounded-lg bg-white p-2 border border-slate-200">
                <dt className="text-slate-500">Redis</dt>
                <dd className="font-semibold text-slate-900 uppercase">{data.redis}</dd>
              </div>
            </dl>
          )}
        </div>
      </div>
    </main>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <SimulatedBanner />
        <Routes>
          <Route path="*" element={<HomeShell />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
