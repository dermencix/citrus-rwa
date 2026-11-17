/**
 * The app-level side of `txStore`: one place that runs, resumes and settles tracked transactions,
 * so they keep going (and keep their hash) when the page that started them is left.
 *
 * Resuming never replays stored calls: steps that were sent are looked up by their hash, the rest
 * are built again by the flow's own button (its `steps` builder, registered under its `flowId`
 * while it is on screen). Without a builder the flow stops as `interrupted` and its page finishes it.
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
import { txStepsRemainingMessage } from "./errors";
import { type TxEntry, txStore } from "./txStore";
import {
  type TxState,
  type TxStep,
  isResumable,
  makeTxIo,
  resumeEntry,
  runTxSteps,
  settleUnindexed,
  stepStatesOf,
} from "./useTx";

/** Builds a flow's steps from the current page state (null: nothing to do / aborted). */
export type StepsBuilder = () => Promise<TxStep[] | null>;

type Tracker = {
  /** Starts the steps as a new tracked entry; `done` is the runner's result. */
  run: (
    steps: TxStep[],
    account: Address | undefined,
    flowId?: string,
  ) => { id: string; done: Promise<boolean> };
  /** Resumes an entry: sent steps by hash, the rest from `fresh` steps, or from the builder its
   *  flow registered; false if it is not resumable or already running. */
  retry: (id: string, fresh?: TxStep[]) => Promise<boolean>;
  isRunning: (id: string) => boolean;
  /** A mounted flow offers its builder, so the "İşlemler" list can finish its runs too. */
  register: (flowId: string, build: StepsBuilder) => () => void;
  hasBuilder: (flowId: string | undefined) => boolean;
};

const TrackerContext = createContext<Tracker | null>(null);

/** Phases left over from a previous page whose outcome is looked up again on load (read-only). */
const RESUME_ON_LOAD: readonly TxState["phase"][] = ["pending", "unconfirmed", "indexing", "unindexed"];

/** A page that went away while a step was being simulated or signed: whether the wallet sent it is
 *  unknown, so it is not looked up or sent; the flow's page decides (its `alreadyDone` checks). */
function interruptedOnLoad(entry: TxEntry): TxState {
  const steps = stepStatesOf(entry);
  const done = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  return {
    ...entry,
    steps,
    phase: "interrupted",
    error: `Sayfa imza sırasında kapandı; cüzdan son adımı göndermiş olabilir. ${txStepsRemainingMessage(done, steps.length - done)}`,
  };
}

export function TxTrackerProvider({ children }: { children: ReactNode }) {
  const config = useConfig();
  const queryClient = useQueryClient();
  const chainId = useAppConfig().config.chain_id;
  const running = useRef(new Set<string>());
  const builders = useRef(new Map<string, StepsBuilder>());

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
      run: (steps, account, flowId) => {
        const id = txStore.start({
          title: steps.map((s) => s.label).join(" → "),
          path: window.location.pathname + window.location.search,
          stepCount: steps.length,
          chainId,
          account,
          flowId,
        });
        return { id, done: track(id, (onState) => runTxSteps(io, { account, chainId }, steps, onState)) };
      },
      retry: async (id, fresh) => {
        const entry = txStore.get(id);
        if (!entry || running.current.has(id)) return false;
        let steps = fresh;
        const build = entry.flowId ? builders.current.get(entry.flowId) : undefined;
        // Only rebuild when something is left to sign; a pure lookup needs no builder.
        if (
          !steps &&
          build &&
          stepStatesOf(entry).some((s) => s.status === "pending" || s.status === "failed")
        ) {
          steps = (await build()) ?? undefined;
        }
        return track(id, (onState) => resumeEntry(io, entry, steps, onState));
      },
      isRunning: (id) => running.current.has(id),
      register: (flowId, build) => {
        builders.current.set(flowId, build);
        return () => {
          if (builders.current.get(flowId) === build) builders.current.delete(flowId);
        };
      },
      hasBuilder: (flowId) => flowId !== undefined && builders.current.has(flowId),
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
          if (entry.phase === "simulating" || entry.phase === "signing") {
            txStore.update(entry.id, interruptedOnLoad(entry));
          } else if (RESUME_ON_LOAD.includes(entry.phase)) {
            void tracker.retry(entry.id);
          }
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
 * (so the button and the header list always agree), `retry` resumes it with freshly built steps.
 * With a `flowId` the button finds its own interrupted run again after navigation or a reload,
 * and registers `build` so the "İşlemler" list can finish it while the button is on screen.
 */
export function useTx(flowId?: string, build?: StepsBuilder) {
  const tracker = useTxTracker();
  const { address } = useConnection();
  const entries = useTxEntries();
  const [entryId, setEntryId] = useState<string>();
  const [dismissed, setDismissed] = useState(false);
  // Our own run, or (until the user starts or dismisses something) an unfinished one of this flow.
  const own = entryId ? entries.find((e) => e.id === entryId) : undefined;
  const adopted =
    !entryId && !dismissed && flowId
      ? entries.find(
          (e) => e.flowId === flowId && isResumable(e) && e.account?.toLowerCase() === address?.toLowerCase(),
        )
      : undefined;
  const entry = own ?? adopted;
  const state: TxState = entry ?? IDLE;

  const buildRef = useRef(build);
  useEffect(() => {
    buildRef.current = build;
  });
  useEffect(() => {
    if (!flowId) return;
    return tracker.register(flowId, async () => (buildRef.current ? buildRef.current() : null));
  }, [flowId, tracker]);

  const run = useCallback(
    (steps: TxStep[]): Promise<boolean> => {
      const { id, done } = tracker.run(steps, address, flowId);
      setEntryId(id);
      return done;
    },
    [address, flowId, tracker],
  );
  /** Resumes this button's entry; `fresh` are the steps built again from the current page. */
  const retry = useCallback(
    (fresh?: TxStep[]): Promise<boolean> => {
      if (!entry) return Promise.resolve(false);
      setEntryId(entry.id);
      return tracker.retry(entry.id, fresh);
    },
    [entry, tracker],
  );
  const reset = useCallback(() => {
    setEntryId(undefined);
    setDismissed(true);
  }, []);
  const busy = ["simulating", "signing", "pending", "indexing"].includes(state.phase);

  return { state, run, retry, reset, busy };
}
