/**
 * The transaction lifecycle every write goes through (design doc M3):
 * simulate -> sign -> pending -> confirmed -> indexed, with decoded revert reasons.
 * Multi-step flows (approve, then list) run their steps in order; every step keeps its own state
 * (done / skipped / sent / failed), so an interrupted flow resumes with only what is left.
 */
import type { QueryClient } from "@tanstack/react-query";
import type { Abi, Address, ContractFunctionArgs, ContractFunctionName, Hash, Log } from "viem";
import { waitForTransactionReceipt as viemWaitForTransactionReceipt } from "viem/actions";
import type { Config } from "wagmi";
import { getConnection, readContract, simulateContract, writeContract } from "wagmi/actions";

import {
  citrusHarvestTokenAbi,
  citrusMarketplaceAbi,
  citrusSeasonManagerAbi,
  citrusTreeNftAbi,
  mockSimAbi,
  halBuyerAbi,
  citrusPriceFeedAbi,
  citrusSpotSettlementAbi,
  simClockAbi,
} from "../generated/contracts";
import { api } from "./api";
import type { ChainView } from "./chainState";
import {
  TX_REVERTED_MESSAGE,
  TxReplacedError,
  WrongNetworkError,
  explainError,
  txStepsRemainingMessage,
  txUnconfirmedMessage,
  txUnindexedMessage,
} from "./errors";

/** Errors of every Citrus contract. A revert can bubble up from a contract the call did not target
 *  (claim -> harvest token -> ERC1155InvalidReceiver), so decoding needs all of them. */
const ALL_ERRORS: Abi = [
  ...new Map(
    [
      citrusSeasonManagerAbi,
      citrusMarketplaceAbi,
      citrusHarvestTokenAbi,
      citrusTreeNftAbi,
      mockSimAbi,
      simClockAbi,
      halBuyerAbi,
      citrusPriceFeedAbi,
      citrusSpotSettlementAbi,
    ]
      .flatMap((abi) => abi.filter((item) => item.type === "error"))
      .map((item) => [item.name, item] as const),
  ).values(),
];

/**
 * simulating:  dry run against current chain state
 * signing:     waiting for the wallet
 * pending:     sent, waiting to be mined
 * indexing:    mined, waiting for the indexer so read models are fresh
 * done:        all steps mined (or already satisfied) and indexed
 * unconfirmed: sent, but the receipt could not be read (RPC error); not a failure, `retry` asks again
 * unindexed:   all steps mined, but the API/indexer is unreachable or behind; not a failure either
 * interrupted: some steps done, the rest not sent and not rebuildable here (after a reload): the
 *              button on the flow's page finishes it
 * error:       a step failed before sending, reverted, or was replaced (cancel / replace)
 */
export type TxPhase =
  | "idle"
  | "simulating"
  | "signing"
  | "pending"
  | "indexing"
  | "done"
  | "unconfirmed"
  | "unindexed"
  | "interrupted"
  | "error";

type Mutability = "nonpayable" | "payable";

// The params object is checked at the call site by `txStep`; inside the runner it is opaque.
export type AnyWrite = { abi: Abi; address: Address; functionName: string; args: readonly unknown[] };

/** A read-only contract call for `alreadyDone` checks. */
export type ReadCall = { abi: Abi; address: Address; functionName: string; args?: readonly unknown[] };

/** What a step's `alreadyDone` / `build` may use: reads, and earlier steps' receipts. */
export type StepContext = {
  account: Address;
  read: (call: ReadCall) => Promise<unknown>;
  /** Receipt of an earlier step of this flow, from this run or looked up by its kept hash;
   *  undefined when that step sent nothing (it was already satisfied). */
  receipt: (stepIndex: number) => Promise<TxReceipt | undefined>;
};

export type TxStep = {
  label: string;
  params?: AnyWrite;
  /** Known before the click (e.g. an approval the page has already read): never sent. */
  skip?: boolean;
  /** Read-only check right before this step would be signed: true marks it as already satisfied
   *  (skipped) instead of sending it. Also what makes a resumed flow skip work done elsewhere. */
  alreadyDone?: (ctx: StepContext) => Promise<boolean>;
  /** Params that depend on an earlier step's result (e.g. an id from its receipt logs). Throw a
   *  `StepDependencyError` when that result cannot be found: the flow stops instead of guessing. */
  build?: (ctx: StepContext) => Promise<AnyWrite>;
  /** A placeholder for a step whose params are not available here (rebuilt from storage). */
  unavailable?: boolean;
};

type StepOptions = Pick<TxStep, "skip" | "alreadyDone">;

/** Builds a type-checked step: functionName and args are validated against the ABI. The third
 *  argument is `skip` (as before) or `{ skip, alreadyDone }`. */
export function txStep<const TAbi extends Abi, TName extends ContractFunctionName<TAbi, Mutability>>(
  label: string,
  params: {
    abi: TAbi;
    address: Address;
    functionName: TName;
    args: ContractFunctionArgs<TAbi, Mutability, TName>;
  },
  options: boolean | StepOptions = false,
): TxStep {
  const opts = typeof options === "boolean" ? { skip: options } : options;
  return { label, params: params as unknown as AnyWrite, ...opts };
}

/** A step whose params are built from earlier steps' results when it is about to run. */
export function txStepFrom<const TAbi extends Abi, TName extends ContractFunctionName<TAbi, Mutability>>(
  label: string,
  build: (ctx: StepContext) => Promise<{
    abi: TAbi;
    address: Address;
    functionName: TName;
    args: ContractFunctionArgs<TAbi, Mutability, TName>;
  }>,
  options: StepOptions = {},
): TxStep {
  return { label, build: build as unknown as TxStep["build"], ...options };
}

/** pending: not sent yet · sent: hash known, outcome not · done: mined as itself ·
 *  skipped: nothing to send (already satisfied) · failed: failed before or after sending. */
export type StepStatus = "pending" | "sent" | "done" | "skipped" | "failed";
export type StepState = { label: string; status: StepStatus; hash?: Hash };

const finishedStep = (s: StepState) => s.status === "done" || s.status === "skipped";

export type TxState = {
  phase: TxPhase;
  stepIndex: number;
  stepCount: number;
  stepLabel?: string;
  /** Every step of the flow with its own state (all phases since multi-step resume). */
  steps?: StepState[];
  /** Chain and account the steps run on; with `hash`, kept in every state once a step was sent. */
  chainId?: number;
  account?: Address;
  hash?: Hash;
  /** The failure (`error`), or what kept the outcome from being known (`unconfirmed`, `unindexed`). */
  error?: string;
  /** Mined, but the read models did not reach it (`unindexed`). */
  indexerLagging?: boolean;
  /** Block of the last mined step, and the block the read models reached (when lagging). */
  minedBlock?: bigint;
  asOfBlock?: bigint | null;
  /** `error` because another transaction took this one's nonce (wallet cancel / replace). */
  replaced?: "cancelled" | "replaced";
};

/** Step states of a state, also for records written before steps were tracked. */
export function stepStatesOf(state: TxState): StepState[] {
  if (state.steps) return state.steps;
  return Array.from({ length: state.stepCount }, (_, i): StepState => {
    const label = i === state.stepIndex ? (state.stepLabel ?? "") : "";
    if (i < state.stepIndex) return { label, status: "done" };
    if (i > state.stepIndex) return { label, status: "pending" };
    if (state.phase === "pending" || state.phase === "unconfirmed")
      return { label, status: "sent", hash: state.hash };
    if (state.phase === "indexing" || state.phase === "unindexed" || state.phase === "done")
      return { label, status: "done", hash: state.hash };
    return { label, status: state.phase === "error" ? "failed" : "pending" };
  });
}

/** Steps not finished yet (sent with an unknown outcome, failed, or not sent). */
export const remainingSteps = (state: TxState): number =>
  stepStatesOf(state).filter((s) => !finishedStep(s)).length;

/** States `retry` continues from: the transaction exists, only its outcome is not known here yet,
 *  or part of a multi-step flow is done and the rest can still be completed. */
export function isResumable(state: TxState): boolean {
  if (state.phase === "unconfirmed") return state.hash !== undefined;
  if (state.phase === "unindexed" || state.phase === "interrupted") return true;
  if (state.phase === "error") {
    const steps = stepStatesOf(state);
    return steps.some(finishedStep) && steps.some((s) => !finishedStep(s));
  }
  return false;
}

/** What the resume button does, in Turkish. */
export function resumeLabel(state: TxState): string {
  const steps = stepStatesOf(state);
  const toSign = steps.filter((s) => s.status === "pending" || s.status === "failed").length;
  if (state.phase === "unindexed" || toSign === 0) return "Yeniden dene";
  return `Kalan ${remainingSteps(state)} adımı tamamla`;
}

const INDEXER_TIMEOUT_MS = 20_000;
/** A receipt wait gives up after this long and ends `unconfirmed` (not failed) instead of hanging:
 *  viem keeps polling silently while the RPC is down. */
const RECEIPT_TIMEOUT_MS = 60_000;

/** Waits until the read models include `block`; returns the block they reached. Throws when the
 *  API cannot be reached. */
async function waitForIndexer(block: bigint): Promise<{ indexed: boolean; asOfBlock: bigint | null }> {
  const deadline = Date.now() + INDEXER_TIMEOUT_MS;
  let asOfBlock: bigint | null = null;
  let answered = false;
  let failure: string | undefined;
  while (Date.now() < deadline) {
    const { data, response } = await api.GET("/indexer/status");
    if (data) {
      answered = true;
      asOfBlock = data.as_of_block != null ? BigInt(data.as_of_block) : null;
      if (asOfBlock !== null && asOfBlock >= block) return { indexed: true, asOfBlock };
    } else {
      failure = `HTTP ${response.status}`;
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  // Never a usable answer (e.g. the dev proxy's 502 while the API is down): unreachable, not behind.
  if (!answered && failure) throw new Error(`API yanıt vermedi (${failure})`);
  return { indexed: false, asOfBlock };
}

/** A wallet "speed up" (repriced) is the same call; "cancel" and "replace" are other transactions. */
export type ReplacementReason = "cancelled" | "replaced" | "repriced";

export type TxReceipt = {
  status: "success" | "reverted";
  blockNumber: bigint;
  transactionHash: Hash;
  replacement?: ReplacementReason;
  logs?: readonly Log[];
};

/** Everything the runner touches outside itself; `useTx` wires wagmi, tests pass fakes. */
export type TxIo = {
  /** The chain the wallet is on right now (asked from the wallet, not a cached value). */
  walletChainId: () => Promise<number | undefined>;
  simulate: (params: AnyWrite, account: Address, chainId: number) => Promise<unknown>;
  write: (request: unknown, chainId: number) => Promise<Hash>;
  /** Receipt of the transaction that took the nonce: `replacement` is set when it is not `hash`.
   *  Resolves with reverted receipts too; throws only when the receipt could not be read. */
  waitForReceipt: (hash: Hash, chainId: number, timeoutMs: number) => Promise<TxReceipt>;
  waitForIndexer: (block: bigint) => Promise<{ indexed: boolean; asOfBlock: bigint | null }>;
  invalidate: () => Promise<void>;
  /** Read-only contract call on the app's chain (for `alreadyDone` checks). */
  read: (call: ReadCall, chainId: number) => Promise<unknown>;
};

/** Where `retry` picks up: the steps' states as they were left, and the last mined block. */
export type TxResume = { steps: StepState[]; minedBlock?: bigint };

/**
 * Runs the steps against `chainId` (the app's chain from GET /config). Every phase names that
 * chain explicitly, and the wallet's chain is checked before simulating and again right before
 * each signature: a wallet on another chain is never asked to sign.
 *
 * Once a step is sent only the chain decides whether it failed: a revert, or another transaction
 * taking its nonce. An unreadable receipt ends in `unconfirmed`, an unreachable or slow indexer in
 * `unindexed`.
 *
 * With `resume`, the flow continues where it was left: first every step that was sent is looked
 * up by its kept hash (never sent again); then `steps` (built fresh by the caller, so prices and
 * amounts are current) run, keeping the steps already done at the same position, re-checking the
 * others' `alreadyDone` against the chain and signing only what is still needed.
 *
 * Returns true when every step is done or was already satisfied (indexed or not).
 */
export async function runTxSteps(
  io: TxIo,
  { account, chainId }: { account: Address | undefined; chainId: number },
  steps: TxStep[],
  onState: (state: TxState) => void,
  resume?: TxResume,
): Promise<boolean> {
  if (!account) {
    onState({ phase: "error", stepIndex: 0, stepCount: steps.length, error: "Önce bir hesap bağlayın" });
    return false;
  }
  const assertNetwork = async () => {
    const wallet = await io.walletChainId();
    if (wallet !== chainId) throw new WrongNetworkError(wallet, chainId);
  };
  // Refreshing the read models must never turn a mined transaction into an error.
  const invalidate = () => io.invalidate().catch(() => undefined);

  let states: StepState[] = resume ? resume.steps.map((s) => ({ ...s })) : [];
  let lastBlock = resume?.minedBlock ?? 0n;
  const receipts = new Map<number, TxReceipt>();
  let last: TxState = { phase: "idle", stepIndex: 0, stepCount: steps.length, chainId, account };
  const set = (state: TxState) => {
    last = state;
    onState(state);
  };
  const baseOf = (i: number) => ({
    stepIndex: i,
    stepCount: states.length,
    stepLabel: states[i]?.label,
    steps: states.map((s) => ({ ...s })),
    chainId,
    account,
  });
  const latestHash = () => [...states].reverse().find((s) => s.hash)?.hash;
  const stop = async () => {
    await invalidate();
    return false;
  };

  /** Waits for the outcome of step `i` (sent with `sent`); false when the flow stops there. */
  const confirm = async (i: number, sent: Hash): Promise<boolean> => {
    states[i] = { ...states[i]!, status: "sent", hash: sent };
    set({ ...baseOf(i), phase: "pending", hash: sent });
    let receipt: TxReceipt;
    try {
      receipt = await io.waitForReceipt(sent, chainId, RECEIPT_TIMEOUT_MS);
    } catch (error) {
      // A lost connection says nothing about the transaction: keep it and let `retry` ask again.
      set({
        ...baseOf(i),
        phase: "unconfirmed",
        hash: sent,
        error: txUnconfirmedMessage(explainError(error).message),
      });
      return false;
    }
    // From here on everything follows the transaction that was mined, which after a speed-up,
    // cancel or replace in the wallet is not the one we sent.
    const hash = receipt.transactionHash;
    const minedBlock = receipt.blockNumber;
    if (receipt.replacement === "cancelled" || receipt.replacement === "replaced") {
      // The mined transaction is something else, which may still have changed state: refresh
      // the read models up to it, but never count it as this step's success.
      states[i] = { ...states[i]!, status: "failed", hash };
      let asOfBlock: bigint | null | undefined;
      try {
        ({ asOfBlock } = await io.waitForIndexer(minedBlock));
      } catch {
        // The failure stands either way; fresher read models are only a bonus.
      }
      set({
        ...baseOf(i),
        phase: "error",
        hash,
        minedBlock,
        asOfBlock,
        replaced: receipt.replacement,
        error: explainError(new TxReplacedError(receipt.replacement)).message,
      });
      return false;
    }
    if (receipt.status !== "success") {
      states[i] = { ...states[i]!, status: "failed", hash };
      set({ ...baseOf(i), phase: "error", hash, minedBlock, error: TX_REVERTED_MESSAGE });
      return false;
    }
    states[i] = { ...states[i]!, status: "done", hash };
    receipts.set(i, receipt);
    if (minedBlock > lastBlock) lastBlock = minedBlock;
    set({ ...baseOf(i), phase: "indexing", hash, minedBlock });
    return true;
  };

  // 1. Resume: settle every step that was sent before, by its hash only.
  for (const [i, s] of states.entries()) {
    if (s.status === "sent" && s.hash && !(await confirm(i, s.hash))) return stop();
  }

  // 2. The steps as built now: a step already done at the same position stays done.
  const before = states;
  const beforeReceipts = new Map(receipts);
  receipts.clear();
  states = steps.map((step, i): StepState => {
    const old = before[i];
    if (old && old.label === step.label && finishedStep(old)) {
      const kept = beforeReceipts.get(i);
      if (kept) receipts.set(i, kept);
      return { ...old };
    }
    return { label: step.label, status: step.skip ? "skipped" : "pending" };
  });

  const ctx: StepContext = {
    account,
    read: (call) => io.read(call, chainId),
    receipt: async (index) => {
      const known = receipts.get(index);
      if (known) return known;
      const hash = states[index]?.status === "done" ? states[index]?.hash : undefined;
      if (!hash) return undefined;
      const receipt = await io.waitForReceipt(hash, chainId, RECEIPT_TIMEOUT_MS);
      receipts.set(index, receipt);
      return receipt;
    },
  };

  // 3. Run what is left.
  for (const [i, step] of steps.entries()) {
    if (finishedStep(states[i]!)) continue;
    if (step.unavailable) {
      // After a reload, without the page's builder: report what is left instead of guessing.
      const done = states.filter(finishedStep).length;
      set({
        ...baseOf(i),
        phase: "interrupted",
        hash: latestHash(),
        minedBlock: lastBlock || undefined,
        error: txStepsRemainingMessage(done, states.length - done),
      });
      return stop();
    }
    let sent: Hash;
    try {
      // Done elsewhere (or by an earlier, interrupted run)? A read-only check, before any signature.
      if (step.alreadyDone && (await step.alreadyDone(ctx).catch(() => false))) {
        states[i] = { ...states[i]!, status: "skipped" };
        set({ ...baseOf(i), phase: "simulating", hash: latestHash() });
        continue;
      }
      await assertNetwork();
      set({ ...baseOf(i), phase: "simulating", hash: latestHash() });
      const params = step.build ? await step.build(ctx) : step.params;
      if (!params) throw new Error(`"${step.label}" adımının çağrısı yok`);
      // Simulation surfaces the revert reason before the user signs anything.
      const request = await io.simulate({ ...params, abi: [...params.abi, ...ALL_ERRORS] }, account, chainId);
      // The wallet may have switched chains while simulating (or between steps).
      await assertNetwork();
      set({ ...baseOf(i), phase: "signing", hash: latestHash() });
      sent = await io.write(request, chainId);
    } catch (error) {
      // Nothing of this step was sent; an earlier step's hash stays visible.
      states[i] = { ...states[i]!, status: "failed" };
      set({ ...baseOf(i), phase: "error", hash: latestHash(), error: explainError(error).message });
      return stop();
    }
    if (!(await confirm(i, sent))) return stop();
  }

  // 4. All done: wait until the read models show it.
  const lastIndex = Math.max(0, states.length - 1);
  if (last.phase !== "indexing") {
    set({ ...baseOf(lastIndex), phase: "indexing", hash: latestHash(), minedBlock: lastBlock || undefined });
  }
  let indexed = false;
  let asOfBlock: bigint | null = null;
  let unreachable: string | undefined;
  try {
    ({ indexed, asOfBlock } = await io.waitForIndexer(lastBlock));
  } catch (error) {
    unreachable = txUnindexedMessage(explainError(error).message);
  }
  await invalidate();
  set({
    ...last,
    ...baseOf(last.stepIndex),
    phase: indexed ? "done" : "unindexed",
    indexerLagging: !indexed,
    minedBlock: lastBlock,
    asOfBlock,
    error: unreachable,
  });
  return true;
}

/**
 * Follow-up of an `unindexed` run: once any API response shows the read models at or past the
 * mined block (the indexer status poll keeps them coming), the run is `done`. The queries are
 * refreshed by the same advance (freshness.ts). Not across a chain reset: that block belongs to
 * another chain.
 */
export function settleUnindexed(state: TxState, view: ChainView): TxState | null {
  if (state.phase !== "unindexed" || state.minedBlock === undefined || view.chainReset) return null;
  const block = view.latest?.asOfBlock ?? null;
  if (block === null || block < state.minedBlock) return null;
  return { ...state, phase: "done", indexerLagging: false, asOfBlock: block, error: undefined };
}

/** The real I/O: wagmi for the wallet, viem's public client for receipts, the API for the indexer. */
export function makeTxIo(config: Config, queryClient: QueryClient): TxIo {
  return {
    walletChainId: async () => {
      const { connector, chainId } = getConnection(config);
      return connector ? await connector.getChainId() : chainId;
    },
    simulate: async (params, account, chainId) =>
      (await simulateContract(config, { ...params, account, chainId } as never)).request,
    // chainId makes viem check the wallet's chain once more as part of sending.
    write: (request, chainId) => writeContract(config, { ...(request as object), chainId } as never),
    // viem's action directly: wagmi's wrapper throws on a reverted receipt, which would be
    // indistinguishable from a lost connection here.
    waitForReceipt: async (hash, chainId, timeoutMs) => {
      let replacement: ReplacementReason | undefined;
      const receipt = await viemWaitForTransactionReceipt(config.getClient({ chainId }), {
        hash,
        timeout: timeoutMs,
        onReplaced: ({ reason }) => {
          replacement = reason;
        },
      });
      return { ...receipt, replacement };
    },
    waitForIndexer,
    invalidate: () => queryClient.invalidateQueries(),
    read: (call, chainId) => readContract(config, { ...call, chainId } as never),
  };
}

/** Stand-ins for steps whose params are not available (rebuilt from storage, no page builder):
 *  steps already done keep their state; the first one still to send stops the flow. */
export function unavailableSteps(state: TxState): TxStep[] {
  return stepStatesOf(state).map((s) => ({ label: s.label, unavailable: true }));
}

/**
 * Picks a tracked flow up again: steps sent before are looked up by their kept hash (never sent
 * again), then the remaining ones run from `steps` (built fresh by the page), or, without them,
 * the flow stops as `interrupted`. Returns true when everything is done.
 */
export async function resumeEntry(
  io: TxIo,
  entry: TxState,
  steps: TxStep[] | undefined,
  onState: (state: TxState) => void,
): Promise<boolean> {
  if (!isResumable(entry) && entry.phase !== "pending" && entry.phase !== "indexing") return false;
  if (entry.chainId === undefined) return false;
  return runTxSteps(
    io,
    { account: entry.account, chainId: entry.chainId },
    steps ?? unavailableSteps(entry),
    onState,
    {
      steps: stepStatesOf(entry),
      minedBlock: entry.minedBlock,
    },
  );
}
