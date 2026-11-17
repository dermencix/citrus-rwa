/**
 * App-wide record of the transactions started through `useTx` / `TxButton`, so a hash and its
 * outcome survive navigation and reloads (design doc M3).
 *
 * Persisted in `localStorage`, not `sessionStorage`: a sent transaction outlives the tab that sent
 * it, and a closed tab should still find it on the next visit. Every entry is scoped to the chain
 * id and the deployment it was sent on (`chainState.ts`); after a chain reset the old entries are
 * hidden for the rest of the page and dropped from storage on the next load, never shown as live.
 *
 * Only what is known for sure is stored: hashes and phases. The steps themselves (ABIs, args) are
 * not, so after a reload an entry can be looked up again but a step that was never sent is never
 * sent from here.
 */
import type { Address, Hash } from "viem";

import type { TxPhase, TxState } from "./useTx";

export const TX_STORE_LIMIT = 20;
const KEY_PREFIX = "citrus.tx.";

export type TxEntry = TxState & {
  id: string;
  /** Step labels, e.g. "SIM onayı → Satın al". */
  title: string;
  /** Page the transaction was started from (path + query), for the link back. */
  path: string;
  /** Identifies the button (flow) that started it, so that button can finish an interrupted run. */
  flowId?: string;
  createdAt: number;
  updatedAt: number;
};

/** What the tracker shows: the runner's phase, with a cancelled/replaced `error` told apart. */
export type TxEntryPhase = TxPhase | "replaced";

export const entryPhase = (entry: TxEntry): TxEntryPhase => (entry.replaced ? "replaced" : entry.phase);

const FINISHED: readonly TxEntryPhase[] = ["idle", "done", "error", "replaced"];

/** Sent or in flight, outcome not settled yet: what the header badge counts. */
export const isUnfinished = (entry: TxEntry): boolean => !FINISHED.includes(entryPhase(entry));

export const unfinishedCount = (entries: readonly TxEntry[]): number => entries.filter(isUnfinished).length;

export type TxScope = { chainId: number; deploymentId: string };

export const storageKey = (scope: TxScope) => `${KEY_PREFIX}${scope.chainId}.${scope.deploymentId}`;

// --- persistence (bigints as decimal strings) --------------------------------------------------

type Stored = Omit<TxEntry, "minedBlock" | "asOfBlock"> & { minedBlock?: string; asOfBlock?: string | null };

export function serializeEntries(entries: readonly TxEntry[]): string {
  const rows: Stored[] = entries.map(({ minedBlock, asOfBlock, ...rest }) => ({
    ...rest,
    minedBlock: minedBlock?.toString(),
    asOfBlock: asOfBlock == null ? asOfBlock : asOfBlock.toString(),
  }));
  return JSON.stringify(rows);
}

export function deserializeEntries(text: string | null): TxEntry[] {
  if (!text) return [];
  try {
    const rows = JSON.parse(text) as Stored[];
    if (!Array.isArray(rows)) return [];
    return rows
      .filter((r) => typeof r?.id === "string" && typeof r.phase === "string")
      .map(({ minedBlock, asOfBlock, ...rest }) => ({
        ...rest,
        hash: rest.hash as Hash | undefined,
        account: rest.account as Address | undefined,
        minedBlock: minedBlock !== undefined ? BigInt(minedBlock) : undefined,
        asOfBlock: asOfBlock == null ? asOfBlock : BigInt(asOfBlock),
      }));
  } catch {
    return []; // a corrupt record is not worth breaking the page for
  }
}

/** Entries worth keeping across a reload: something was sent (there is a hash to look up). */
const persistable = (entry: TxEntry) => entry.hash !== undefined;

// --- the store ----------------------------------------------------------------------------------

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;

export class TxStore {
  private entries: TxEntry[] = [];
  private scope: TxScope | null = null;
  /** The page's chain was reset: old entries are hidden and nothing is persisted any more. */
  private resetSeen = false;
  private readonly listeners = new Set<() => void>();
  private seq = 0;

  constructor(
    private readonly storage: StorageLike | null,
    private readonly now: () => number = Date.now,
  ) {}

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  /** Newest first. A new array on every change (for `useSyncExternalStore`). */
  getEntries = (): readonly TxEntry[] => this.entries;

  get(id: string): TxEntry | undefined {
    return this.entries.find((e) => e.id === id);
  }

  get chainReset(): boolean {
    return this.resetSeen;
  }

  /**
   * Binds the store to the deployment the page reads from. The first call loads what was
   * persisted for it (and drops what other deployments of the chain left behind); later calls
   * with the same scope do nothing. Returns the entries that were loaded.
   */
  setScope(scope: TxScope): TxEntry[] {
    if (this.resetSeen) return [];
    if (this.scope) {
      if (this.scope.chainId === scope.chainId && this.scope.deploymentId === scope.deploymentId) return [];
      this.markChainReset();
      return [];
    }
    this.scope = scope;
    this.dropOtherDeployments(scope);
    const loaded = deserializeEntries(this.read(storageKey(scope)));
    const known = new Set(this.entries.map((e) => e.id));
    const fresh = loaded.filter((e) => !known.has(e.id));
    this.entries = [...this.entries, ...fresh]
      .sort((a, b) => b.createdAt - a.createdAt)
      .slice(0, TX_STORE_LIMIT);
    this.persist();
    this.emit();
    return fresh;
  }

  /** Another deployment showed up while the page is open: hide everything, persist nothing more.
   *  The stored record of the old deployment is left alone (it is dropped on the next load). */
  markChainReset(): void {
    if (this.resetSeen) return;
    this.resetSeen = true;
    this.entries = [];
    this.emit();
  }

  /** Starts a new entry; returns its id. */
  start(
    init: Pick<TxEntry, "title" | "path" | "stepCount"> & Partial<TxState> & { flowId?: string },
  ): string {
    const id = `${this.now().toString(36)}-${(this.seq++).toString(36)}`;
    const at = this.now();
    const entry: TxEntry = { phase: "idle", stepIndex: 0, ...init, id, createdAt: at, updatedAt: at };
    // After a chain reset new entries still show (in memory: `persist` is off), so a button's
    // progress stays visible; only the old chain's entries are hidden.
    this.entries = [entry, ...this.entries].slice(0, TX_STORE_LIMIT);
    this.persist();
    this.emit();
    return id;
  }

  /** Replaces the entry's transaction state; title, path and creation time stay. */
  update(id: string, state: TxState): void {
    const index = this.entries.findIndex((e) => e.id === id);
    if (index < 0) return;
    const old = this.entries[index]!;
    const next: TxEntry = {
      ...state,
      id,
      title: old.title,
      path: old.path,
      flowId: old.flowId,
      createdAt: old.createdAt,
      updatedAt: this.now(),
    };
    this.entries = this.entries.map((e, i) => (i === index ? next : e));
    this.persist();
    this.emit();
  }

  /** Removes finished entries; unfinished ones stay. */
  clearFinished(): void {
    this.entries = this.entries.filter(isUnfinished);
    this.persist();
    this.emit();
  }

  private persist(): void {
    if (!this.scope || this.resetSeen || !this.storage) return;
    try {
      this.storage.setItem(storageKey(this.scope), serializeEntries(this.entries.filter(persistable)));
    } catch {
      // Storage full or blocked: the in-memory list still works for this page.
    }
  }

  private read(key: string): string | null {
    try {
      return this.storage?.getItem(key) ?? null;
    } catch {
      return null;
    }
  }

  private dropOtherDeployments(scope: TxScope): void {
    if (!this.storage) return;
    const prefix = `${KEY_PREFIX}${scope.chainId}.`;
    const keep = storageKey(scope);
    try {
      const stale: string[] = [];
      for (let i = 0; i < this.storage.length; i++) {
        const key = this.storage.key(i);
        if (key?.startsWith(prefix) && key !== keep) stale.push(key);
      }
      stale.forEach((key) => this.storage?.removeItem(key));
    } catch {
      // Not worth failing over.
    }
  }

  private emit(): void {
    this.listeners.forEach((listener) => listener());
  }
}

function browserStorage(): StorageLike | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

/** The app's one store. */
export const txStore = new TxStore(browserStorage());
