/** Which chain state the read models reflect, from the headers every API read carries
 *  (backend `citrus/api/chain_state.py`). */
import { useSyncExternalStore } from "react";

export type SyncStatus = "synced" | "projecting" | "empty";

export type ChainState = {
  asOfBlock: bigint | null;
  asOfBlockHash: string | null;
  syncStatus: SyncStatus;
  deploymentId: string | null;
};

export type ChainView = {
  /** The newest state seen in a response. */
  latest: ChainState | null;
  /** The deployment the page started with; a different one means the chain was reset. */
  deploymentId: string | null;
  chainReset: boolean;
};

export const HEADERS = {
  asOfBlock: "X-Citrus-As-Of-Block",
  asOfBlockHash: "X-Citrus-As-Of-Block-Hash",
  syncStatus: "X-Citrus-Sync-Status",
  deployment: "X-Citrus-Deployment",
} as const;

const SYNC_STATUSES: readonly SyncStatus[] = ["synced", "projecting", "empty"];

/** Null when the response does not come from a database read (e.g. `/health`, errors). */
export function parseChainState(headers: Headers): ChainState | null {
  const status = headers.get(HEADERS.syncStatus);
  if (!status || !SYNC_STATUSES.includes(status as SyncStatus)) return null;
  const block = headers.get(HEADERS.asOfBlock);
  return {
    asOfBlock: block && /^\d+$/.test(block) ? BigInt(block) : null,
    asOfBlockHash: headers.get(HEADERS.asOfBlockHash),
    syncStatus: status as SyncStatus,
    deploymentId: headers.get(HEADERS.deployment),
  };
}

/** Pure step: the first deployment seen is kept; another one later flags a reset for good. */
export function advance(view: ChainView, next: ChainState): ChainView {
  const deploymentId = view.deploymentId ?? next.deploymentId;
  const reset =
    view.chainReset ||
    (deploymentId !== null && next.deploymentId !== null && next.deploymentId !== deploymentId);
  return { latest: next, deploymentId, chainReset: reset };
}

let view: ChainView = { latest: null, deploymentId: null, chainReset: false };
const listeners = new Set<() => void>();

export function recordResponse(response: Response): void {
  const next = parseChainState(response.headers);
  if (!next) return;
  view = advance(view, next);
  listeners.forEach((listener) => listener());
}

export function getChainView(): ChainView {
  return view;
}

/** Calls `listener` after every response that carried chain state; returns the unsubscribe. */
export function subscribeChainView(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useChainView(): ChainView {
  return useSyncExternalStore(subscribeChainView, () => view);
}
