/**
 * Keeps screen data as fresh as the indexer. Every API read reports the block its data is at
 * (`chainState.ts`); the indexer status is polled anyway, so when that block moves past what the
 * page has read, the `["api", …]` queries are invalidated once. TanStack Query then refetches the
 * active ones only. No WebSocket, no extra polling.
 *
 * Only a real advance counts: the refetched queries come back at the same block and trigger
 * nothing, and an older block arriving late (slow request) is ignored. After a chain reset
 * (another deployment) nothing is refreshed: the reset banner asks for a full reload instead of
 * mixing two chains on one page.
 */
import type { QueryClient, QueryKey } from "@tanstack/react-query";

import { type ChainView, getChainView, subscribeChainView } from "./chainState";

/** The indexer status query: it is the poll that notices an advance, never refreshed by it. */
export const INDEXER_STATUS_KEY = ["api", "indexer"] as const;

/** Every read model query except the indexer status. */
export function isRefreshable(queryKey: QueryKey): boolean {
  return queryKey[0] === "api" && queryKey[1] !== INDEXER_STATUS_KEY[1];
}

/** The block the page's data was last refreshed for (null until the first response). */
export type Watermark = bigint | null;

/** Pure step: whether this view should refresh the queries, and the new watermark. */
export function nextRefresh(
  watermark: Watermark,
  view: ChainView,
): { refresh: boolean; watermark: Watermark } {
  const block = view.latest?.asOfBlock ?? null;
  if (view.chainReset || block === null) return { refresh: false, watermark };
  // The first block seen is what the page is being read at right now.
  if (watermark === null) return { refresh: false, watermark: block };
  if (block > watermark) return { refresh: true, watermark: block };
  return { refresh: false, watermark };
}

/** Wires the step to the chain view and the query client; returns the unsubscribe function. */
export function startFreshness(queryClient: QueryClient): () => void {
  let watermark: Watermark = null;
  const check = () => {
    const step = nextRefresh(watermark, getChainView());
    watermark = step.watermark;
    if (step.refresh) {
      void queryClient.invalidateQueries({ predicate: (query) => isRefreshable(query.queryKey) });
    }
  };
  check();
  return subscribeChainView(check);
}
