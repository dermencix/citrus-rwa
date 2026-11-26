/** TanStack Query hooks for the read API. Every key starts with "api" so one invalidation
 *  after a transaction refreshes all read models. */
import { useQuery } from "@tanstack/react-query";

import { allPages, api, ApiError, PAGE_SIZE, type S, unwrap } from "./api";
import { INDEXER_STATUS_KEY } from "./freshness";

const KEY = "api";

export const useClock = () =>
  useQuery({ queryKey: [KEY, "clock"], queryFn: () => unwrap(api.GET("/clock")) });

export const useIndexerStatus = () =>
  useQuery({
    queryKey: INDEXER_STATUS_KEY,
    queryFn: () => unwrap(api.GET("/indexer/status")),
    // The one poll: its chain-state headers also drive the refresh of everything else (freshness.ts).
    refetchInterval: 3_000,
  });

export const ME_KEY = [KEY, "me"] as const;

/** The SIWE session's account, or null when signed out. */
export async function fetchMe() {
  const { data, response } = await api.GET("/auth/me");
  if (response.status === 401) return null;
  return data ?? null;
}

export const useMe = () => useQuery({ queryKey: ME_KEY, queryFn: fetchMe });

export const useTrees = () =>
  useQuery({
    queryKey: [KEY, "trees"],
    queryFn: () => allPages((after) => api.GET("/trees", { params: { query: { limit: PAGE_SIZE, after } } })),
  });

export const useTree = (treeId: number) =>
  useQuery({
    queryKey: [KEY, "trees", treeId],
    queryFn: () => unwrap(api.GET("/trees/{tree_id}", { params: { path: { tree_id: treeId } } })),
  });

export const useFarmOperations = (treeId: number) =>
  useQuery({
    queryKey: [KEY, "trees", treeId, "ops"],
    queryFn: () =>
      unwrap(api.GET("/trees/{tree_id}/farm-operations", { params: { path: { tree_id: treeId } } })),
  });

export const useSeasons = () =>
  useQuery({
    queryKey: [KEY, "seasons"],
    queryFn: () =>
      allPages((after) => api.GET("/seasons", { params: { query: { limit: PAGE_SIZE, after } } })),
  });

export const useSeason = (seasonId: number) =>
  useQuery({
    queryKey: [KEY, "seasons", seasonId],
    queryFn: () => unwrap(api.GET("/seasons/{season_id}", { params: { path: { season_id: seasonId } } })),
  });

export const useSeasonTrees = (seasonId: number) =>
  useQuery({
    queryKey: [KEY, "seasons", seasonId, "trees"],
    queryFn: () =>
      allPages((after) =>
        api.GET("/seasons/{season_id}/trees", {
          params: { path: { season_id: seasonId }, query: { limit: PAGE_SIZE, after } },
        }),
      ),
  });

export const useSeasonCapacity = (seasonId: number) =>
  useQuery({
    queryKey: [KEY, "seasons", seasonId, "capacity"],
    queryFn: () =>
      unwrap(api.GET("/seasons/{season_id}/capacity", { params: { path: { season_id: seasonId } } })),
  });

export const useReports = (
  query: { season?: number; status?: "Pending" | "Approved" | "Rejected"; producer?: string } = {},
  enabled = true,
) =>
  useQuery({
    queryKey: [KEY, "reports", query],
    enabled,
    queryFn: () =>
      allPages((after) => api.GET("/reports", { params: { query: { ...query, limit: PAGE_SIZE, after } } })),
  });

export const useLots = () =>
  useQuery({
    queryKey: [KEY, "lots"],
    queryFn: () => allPages((after) => api.GET("/lots", { params: { query: { limit: PAGE_SIZE, after } } })),
  });

export const useLot = (lotId: number, enabled = true) =>
  useQuery({
    queryKey: [KEY, "lots", lotId],
    queryFn: () => unwrap(api.GET("/lots/{lot_id}", { params: { path: { lot_id: lotId } } })),
    enabled,
  });

export const usePortfolio = (address: string | undefined) =>
  useQuery({
    queryKey: [KEY, "portfolio", address],
    enabled: Boolean(address),
    queryFn: () =>
      unwrap(api.GET("/accounts/{address}/portfolio", { params: { path: { address: address ?? "" } } })),
  });

/** M11: the account's fee-bearing trees per fixed-fee or hybrid season (paid, due, forfeited). */
export const useServiceFees = (address: string | undefined) =>
  useQuery({
    queryKey: [KEY, "service-fees", address],
    enabled: Boolean(address),
    queryFn: () =>
      unwrap(api.GET("/accounts/{address}/service-fees", { params: { path: { address: address ?? "" } } })),
  });

/** `active`: open listings only; dead ones (expired, epoch-cancelled, tree moved; ADR-0010) can
 * never be bought, so they are left out too. The seller still sees them in the dashboard. */
export type ListingStatus = S["ListingOut"]["status"];

/** Every listing that can still be bought: now (`buyable`) or once the seller holds the token and
 *  approval again (`stale`). Dead and closed listings never come back. */
export const ALIVE: ListingStatus[] = ["buyable", "stale"];

export type ListingFilter = {
  status?: ListingStatus[];
  asset_type?: "Tree" | "Harvest";
  token?: number;
  seller?: string;
};

/** Filtered by the API (SQL), not in the browser: a tree page loads only that tree's listings. */
export const useListings = (filter: ListingFilter = { status: ALIVE }) =>
  useQuery({
    queryKey: [KEY, "listings", filter],
    queryFn: () =>
      allPages((after) =>
        api.GET("/listings", { params: { query: { ...filter, limit: PAGE_SIZE, after } } }),
      ),
  });

export const useTrades = () =>
  useQuery({
    queryKey: [KEY, "trades"],
    queryFn: () =>
      allPages((after) => api.GET("/trades", { params: { query: { limit: PAGE_SIZE, after } } })),
  });

export const useCrops = () =>
  useQuery({ queryKey: [KEY, "crops"], queryFn: () => unwrap(api.GET("/crops")) });

export const useSimSupply = () =>
  useQuery({ queryKey: [KEY, "sim-supply"], queryFn: () => unwrap(api.GET("/sim/supply")) });

export const useMoneySupply = () =>
  useQuery({
    queryKey: [KEY, "analytics", "money"],
    queryFn: () => unwrap(api.GET("/analytics/money-supply")),
  });

export const useStock = () =>
  useQuery({ queryKey: [KEY, "analytics", "stock"], queryFn: () => unwrap(api.GET("/analytics/stock")) });

export const usePrices = () =>
  useQuery({ queryKey: [KEY, "analytics", "prices"], queryFn: () => unwrap(api.GET("/analytics/prices")) });

export const useHalProducts = () =>
  useQuery({ queryKey: [KEY, "hal", "products"], queryFn: () => unwrap(api.GET("/hal/products")) });

export const useFeed = () =>
  useQuery({
    queryKey: [KEY, "feed"],
    queryFn: () => unwrap(api.GET("/feed/latest", { params: { query: {} } })),
  });

export const useDataSources = () =>
  useQuery({ queryKey: [KEY, "data", "sources"], queryFn: () => unwrap(api.GET("/data/sources")) });

export const useForecast = (cropId: number | undefined) =>
  useQuery({
    queryKey: [KEY, "forecast", cropId],
    queryFn: () => unwrap(api.GET("/analytics/forecast", { params: { query: { crop_id: cropId! } } })),
    enabled: cropId !== undefined,
  });

export const useMlEvaluation = () =>
  useQuery({ queryKey: [KEY, "ml", "evaluation"], queryFn: () => unwrap(api.GET("/ml/evaluation")) });

export const useSeasonRisk = (seasonId: number) =>
  useQuery({
    queryKey: [KEY, "seasons", seasonId, "risk"],
    queryFn: () =>
      unwrap(api.GET("/seasons/{season_id}/risk", { params: { path: { season_id: seasonId } } })),
  });

export const useRiskCalendar = () =>
  useQuery({ queryKey: [KEY, "risk-calendar"], queryFn: () => unwrap(api.GET("/analytics/risk-calendar")) });

export const useSeasonPlan = (seasonId: number, account?: string) =>
  useQuery({
    queryKey: [KEY, "seasons", seasonId, "plan", account ?? null],
    queryFn: () =>
      unwrap(
        api.GET("/seasons/{season_id}/plan", {
          params: { path: { season_id: seasonId }, query: account ? { account } : {} },
        }),
      ),
  });

export const useTreeValues = () =>
  useQuery({ queryKey: [KEY, "valuation", "trees"], queryFn: () => unwrap(api.GET("/valuation/trees")) });

export const useTreeValue = (treeId: number) =>
  useQuery({
    queryKey: [KEY, "valuation", "trees", treeId],
    queryFn: () => unwrap(api.GET("/valuation/trees/{tree_id}", { params: { path: { tree_id: treeId } } })),
  });

/** Chain events of a tree or lot, oldest first (every page). */
export const useHistory = (kind: "tree" | "lot", id: number) =>
  useQuery({
    queryKey: [KEY, kind === "tree" ? "trees" : "lots", id, "history"],
    queryFn: () =>
      allPages((after) =>
        kind === "tree"
          ? api.GET("/trees/{tree_id}/history", {
              params: { path: { tree_id: id }, query: { limit: PAGE_SIZE, after } },
            })
          : api.GET("/lots/{lot_id}/history", {
              params: { path: { lot_id: id }, query: { limit: PAGE_SIZE, after } },
            }),
      ),
  });

// ---------------------------------------------------------------- spot exchange (M7.5)

/** Engine data carries no block, so the indexer's chain-state refresh does not cover it: these
 *  refresh on the engine's live feed (`engineFeed.ts`) and otherwise poll. */
export const EXCHANGE_KEY = [KEY, "exchange"] as const;
const EXCHANGE_POLL_MS = 3_000;

/** A lot's book in the engine; null when the lot has none (not registered yet, or closed). */
export const useSpotBook = (lotId: number | undefined, live = false) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "book", lotId],
    enabled: lotId !== undefined,
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: async () => {
      try {
        return await unwrap(
          api.GET("/exchange/books/{lot_id}", {
            params: { path: { lot_id: lotId ?? 0 }, query: { depth: 20 } },
          }),
        );
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });

export const useMySpotOrders = (trader: string | undefined, state: "open" | "all" = "open", live = false) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "orders", trader, state],
    enabled: Boolean(trader),
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: () =>
      unwrap(api.GET("/exchange/orders", { params: { query: { trader: trader ?? "", state } } })),
  });

/** Market quality of the exchange over the last `days` sim days (M7.6.3): a statistic, refreshed slowly. */
export const useExchangeMetrics = (days: number) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "metrics", days],
    refetchInterval: 30_000,
    queryFn: () => unwrap(api.GET("/exchange/metrics", { params: { query: { days } } })),
  });

/** The exchange's taker fee in force (M7 review): projected from the contract's `FeeSet`, the
 *  same rate the API's order checks, the engine and the bots use. Changes only by an admin. */
export const useExchangeFee = () =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "fee"],
    refetchInterval: 30_000,
    queryFn: () => unwrap(api.GET("/exchange/fee")),
  });

/** What the exchange's bots see of a lot (M8.6): the trader presets' expectation before their noise
 *  and the market maker's centre. Moves with the book, so it refreshes on the engine's feed too. */
export const useBotSignals = (lotId: number, live = false) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "signals", lotId],
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: () => unwrap(api.GET("/exchange/signals", { params: { query: { lot: lotId } } })),
  });

export const useSpotFills = (filter: { lot?: number; trader?: string }, live = false) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "fills", filter],
    enabled: filter.lot !== undefined || Boolean(filter.trader),
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: () =>
      allPages((after) =>
        api.GET("/exchange/fills", { params: { query: { ...filter, limit: PAGE_SIZE, after } } }),
      ),
  });

// ---------------------------------------------------------------- trading terminal (M8)

export interface CandleQuery {
  lot?: number;
  crop?: number;
  grade?: number;
  year?: number;
  interval: "day" | "week" | "month";
}

/** OHLCV of a lot or a product on the sim calendar (M8.1). Matches show up as soon as the engine
 *  makes them, so these refresh on the engine's feed like the book. */
export const useCandles = (q: CandleQuery, live = false, enabled = true) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "candles", q],
    enabled: enabled && (q.lot !== undefined || (q.crop !== undefined && q.grade !== undefined)),
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: () => unwrap(api.GET("/exchange/candles", { params: { query: q } })),
  });

export const useSpotTrades = (
  filter: { lot?: number; crop?: number; grade?: number; year?: number },
  live = false,
) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "trades", filter],
    enabled: filter.lot !== undefined || (filter.crop !== undefined && filter.grade !== undefined),
    refetchInterval: live ? false : EXCHANGE_POLL_MS,
    queryFn: () =>
      allPages((after) =>
        api.GET("/exchange/trades", { params: { query: { ...filter, limit: PAGE_SIZE, after } } }),
      ),
  });

/** An account's positions (M8.5): average cost, realized results, today's Hal and book values.
 *  Chain data and the engine's bids: refreshed with both. */
export const usePositions = (address: string | undefined, live = false) =>
  useQuery({
    queryKey: [...EXCHANGE_KEY, "positions", address],
    enabled: Boolean(address),
    refetchInterval: live ? false : 10_000,
    queryFn: () =>
      unwrap(api.GET("/accounts/{address}/positions", { params: { path: { address: address ?? "" } } })),
  });
