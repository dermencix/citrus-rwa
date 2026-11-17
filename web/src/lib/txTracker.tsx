/**
 * The app-level side of `txStore`: one place that runs, resumes and settles tracked transactions,
 * so they keep going (and keep their hash) when the page that started them is left.
 */
import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { Address } from "viem";
import { useConfig, useConnection } from "wagmi";

import { getChainView, subscribeChainView } from "./chainState";
import { useAppConfig } from "./config";
import { type TxEntry, txStore } from "./txStore";
import { type TxState, type TxStep, makeTxIo, resumeEntry, runTxSteps, settleUnindexed } from "./useTx";

type Tracker = {
  /** Starts the steps as a new tracked entry; `done` is the runner's result. */
  run: (steps: TxStep[], account: Address | undefined) => { id: string; done: Promise<boolean> };
  /** Looks a sent entry up again by its hash (never re-sends); false if not resumable/running. */
  retry: (id: string) => Promise<boolean>;
  isRunning: (id: string) => boolean;
};

const TrackerContext = createContext<Tracker | null>(null);

/** Phases left over from a previous page that are picked up again on load (read-only). */
const RESUME_ON_LOAD: readonly TxState["phase"][] = ["pending", "unconfirmed", "indexing", "unindexed"];

export function TxTrackerProvider({ children }: { children: ReactNode }) {
  const config = useConfig();
  const queryClient = useQueryClient();
  const chainId = useAppConfig().config.chain_id;
  // Steps by entry id, this page session only (ABIs and args are not persisted).
  const steps = useRef(new Map<string, TxStep[]>());
  const running = useRef(new Set<string>());

  const tracker = useMemo<Tracker>(() => {
    const io = makeTxIo(config, queryClient);
    const track = async (id: string, work: (onState: (s: TxState) => void) => Promise<boolean>) => {
      if (running.current.has(id)) return false;
      running.current.add(id);
      try {
        return await work((state) => txStore.update(id, state));
      } finally {
        running.current.delete(id);
      }
    };
    return {
      run: (list, account) => {
        const todo = list.filter((s) => !s.skip);
        const id = txStore.start({
          title: todo.map((s) => s.label).join(" → "),
          path: window.location.pathname + window.location.search,
          stepCount: todo.length,
          chainId,
          account,
        });
        steps.current.set(id, list);
        return { id, done: track(id, (onState) => runTxSteps(io, { account, chainId }, list, onState)) };
      },
      retry: async (id) => {
        const entry = txStore.get(id);
        if (!entry) return false;
        return track(id, (onState) => resumeEntry(io, entry, steps.current.get(id), onState));
      },
      isRunning: (id) => running.current.has(id),
    };
  }, [chainId, config, queryClient]);

  useEffect(() => {
    const sync = () => {
      const view = getChainView();
      if (view.chainReset) {
        txStore.markChainReset();
        return;
      }
      if (view.deploymentId) {
        // First time the deployment is known: load this deployment's entries and pick up the ones
        // whose outcome was still open when the previous page went away.
        const loaded = txStore.setScope({ chainId, deploymentId: view.deploymentId });
        for (const entry of loaded) {
          if (entry.hash && RESUME_ON_LOAD.includes(entry.phase)) void tracker.retry(entry.id);
        }
      }
      // An `unindexed` entry is done once any response shows the read models at its block.
      for (const entry of txStore.getEntries()) {
        if (tracker.isRunning(entry.id)) continue;
        const settled = settleUnindexed(entry, view);
        if (settled) txStore.update(entry.id, settled);
      }
    };
    sync();
    return subscribeChainView(sync);
  }, [chainId, tracker]);

  return <TrackerContext.Provider value={tracker}>{children}</TrackerContext.Provider>;
}

export function useTxTracker(): Tracker {
  const tracker = useContext(TrackerContext);
  if (!tracker) throw new Error("TxTrackerProvider missing");
  return tracker;
}

/** All tracked entries, newest first. */
export function useTxEntries(): readonly TxEntry[] {
  return useSyncExternalStore(txStore.subscribe, txStore.getEntries);
}

const IDLE: TxState = { phase: "idle", stepIndex: 0, stepCount: 0 };

/**
 * One button's view of the tracker: `run` starts a tracked entry, `state` is read from the store
 * (so the button and the header list always agree), `retry` resumes it by its hash.
 */
export function useTx() {
  const tracker = useTxTracker();
  const { address } = useConnection();
  const entries = useTxEntries();
  const [entryId, setEntryId] = useState<string>();
  const state: TxState = (entryId && entries.find((e) => e.id === entryId)) || IDLE;

  const run = useCallback(
    (steps: TxStep[]): Promise<boolean> => {
      const { id, done } = tracker.run(steps, address);
      setEntryId(id);
      return done;
    },
    [address, tracker],
  );
  const retry = useCallback(
    (): Promise<boolean> => (entryId ? tracker.retry(entryId) : Promise.resolve(false)),
    [entryId, tracker],
  );
  const reset = useCallback(() => setEntryId(undefined), []);
  const busy = ["simulating", "signing", "pending", "indexing"].includes(state.phase);

  return { state, run, retry, reset, busy };
}
