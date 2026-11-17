import "./index.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { WagmiProvider } from "wagmi";

import { App } from "./App";
import { type AppConfig, ContractsContext, loadConfig, makeContracts, makeWagmiConfig } from "./lib/config";
import { startFreshness } from "./lib/freshness";
import { TxTrackerProvider } from "./lib/txTracker";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 5_000, refetchOnWindowFocus: false, retry: 1 } },
});

function Root() {
  const [config, setConfig] = useState<AppConfig>();
  const [error, setError] = useState<string>();
  // Refetch the read models whenever the indexer moves past what the page shows.
  useEffect(() => startFreshness(queryClient), []);
  useEffect(() => {
    loadConfig().then(setConfig, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);
  const wagmiConfig = useMemo(() => (config ? makeWagmiConfig(config) : undefined), [config]);
  const contracts = useMemo(() => (config ? { config, contracts: makeContracts(config) } : null), [config]);

  if (error) {
    return (
      <div className="mx-auto mt-24 max-w-lg card">
        <h1>API'ye ulaşılamadı</h1>
        <p className="mt-2 text-sm text-stone-600">
          Backend çalışıyor mu? <code className="font-mono">cd backend && uv run citrus api</code>
        </p>
        <p className="mt-2 text-xs text-red-600">{error}</p>
      </div>
    );
  }
  if (!wagmiConfig || !contracts) return <p className="mt-24 text-center text-stone-400">Yükleniyor…</p>;

  return (
    <WagmiProvider config={wagmiConfig}>
      <QueryClientProvider client={queryClient}>
        <ContractsContext.Provider value={contracts}>
          <TxTrackerProvider>
            <BrowserRouter>
              <App />
            </BrowserRouter>
          </TxTrackerProvider>
        </ContractsContext.Provider>
      </QueryClientProvider>
    </WagmiProvider>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("#root missing");
createRoot(root).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
