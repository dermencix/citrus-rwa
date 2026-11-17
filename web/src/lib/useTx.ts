/**
 * The transaction lifecycle every write goes through (design doc M3):
 * simulate -> sign -> pending -> confirmed -> indexed, with decoded revert reasons.
 * Multi-step flows (approve, then list) run their steps in order and skip finished ones.
 */
import type { QueryClient } from "@tanstack/react-query";
import {
  type Abi,
  type Address,
  type ContractFunctionArgs,
  type ContractFunctionName,
  type Hash,
  zeroAddress,
} from "viem";
import { waitForTransactionReceipt as viemWaitForTransactionReceipt } from "viem/actions";
import type { Config } from "wagmi";
import { getConnection, simulateContract, writeContract } from "wagmi/actions";

import {
  citrusHarvestTokenAbi,
  citrusMarketplaceAbi,
  citrusSeasonManagerAbi,
  citrusTreeNftAbi,
  mockSimAbi,
  halBuyerAbi,
  citrusPriceFeedAbi,
  simClockAbi,
} from "../generated/contracts";
import { api } from "./api";
import type { ChainView } from "./chainState";
import {
  TX_REVERTED_MESSAGE,
  TxReplacedError,
  WrongNetworkError,
  explainError,
  txUnconfirmedMessage,
  txStepsNotSentMessage,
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
 * done:        all steps mined and indexed
 * unconfirmed: sent, but the receipt could not be read (RPC error); not a failure, `retry` asks again
 * unindexed:   all steps mined, but the API/indexer is unreachable or behind; not a failure either
 * error:       nothing was sent, or what was mined reverted / is not this call (cancel, replace)
 */
export type TxPhase =
  "idle" | "simulating" | "signing" | "pending" | "indexing" | "done" | "unconfirmed" | "unindexed" | "error";

type Mutability = "nonpayable" | "payable";

// The params object is checked at the call site by `txStep`; inside the runner it is opaque.
export type AnyWrite = { abi: Abi; address: Address; functionName: string; args: readonly unknown[] };

export type TxStep = { label: string; params: AnyWrite; skip?: boolean };

/** Builds a type-checked step: functionName and args are validated against the ABI. */
export function txStep<const TAbi extends Abi, TName extends ContractFunctionName<TAbi, Mutability>>(
  label: string,
  params: {
    abi: TAbi;
    address: Address;
    functionName: TName;
    args: ContractFunctionArgs<TAbi, Mutability, TName>;
  },
  skip = false,
): TxStep {
  return { label, params: params as unknown as AnyWrite, skip };
}

export type TxState = {
  phase: TxPhase;
  stepIndex: number;
  stepCount: number;
  stepLabel?: string;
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

/** States `retry` continues from: the transaction exists, only its outcome is not known here yet. */
export const isResumable = (state: TxState): boolean =>
  (state.phase === "unconfirmed" || state.phase === "unindexed") && state.hash !== undefined;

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
};

/** Where `retry` picks up: the kept hash of a sent step, or the block every step was mined in. */
export type TxResume = Pick<TxState, "stepIndex" | "minedBlock"> & {
  phase: "unconfirmed" | "unindexed";
  hash: Hash;
};

/**
 * Runs the steps against `chainId` (the app's chain from GET /config). Every phase names that
 * chain explicitly, and the wallet's chain is checked before simulating and again right before
 * each signature: a wallet on another chain is never asked to sign.
 *
 * Once a step is sent only the chain decides whether it failed: a revert, or another transaction
 * taking its nonce. An unreadable receipt ends in `unconfirmed`, an unreachable or slow indexer in
 * `unindexed`; `resume` continues from either with the kept hash and never sends it again.
 * Returns true when every step was mined as itself (indexed or not).
 */
export async function runTxSteps(
  io: TxIo,
  { account, chainId }: { account: Address | undefined; chainId: number },
  steps: TxStep[],
  onState: (state: TxState) => void,
  resume?: TxResume,
): Promise<boolean> {
  const todo = steps.filter((s) => !s.skip);
  if (!account) {
    onState({ phase: "error", stepIndex: 0, stepCount: todo.length, error: "Önce bir hesap bağlayın" });
    return false;
  }
  const assertNetwork = async () => {
    const wallet = await io.walletChainId();
    if (wallet !== chainId) throw new WrongNetworkError(wallet, chainId);
  };
  // Refreshing the read models must never turn a mined transaction into an error.
  const invalidate = () => io.invalidate().catch(() => undefined);
  let lastBlock = resume?.minedBlock ?? 0n;
  let last: TxState = { phase: "idle", stepIndex: 0, stepCount: todo.length, chainId, account };
  const set = (state: TxState) => {
    last = state;
    onState(state);
  };
  const baseOf = (i: number) => ({
    stepIndex: i,
    stepCount: todo.length,
    stepLabel: todo[i]?.label,
    chainId,
    account,
  });

  /** Waits for a sent step's outcome; false when the flow stops there. */
  const confirm = async (i: number, sent: Hash): Promise<boolean> => {
    const base = baseOf(i);
    set({ ...base, phase: "pending", hash: sent });
    let receipt: TxReceipt;
    try {
      receipt = await io.waitForReceipt(sent, chainId, RECEIPT_TIMEOUT_MS);
    } catch (error) {
      // A lost connection says nothing about the transaction: keep it and let `retry` ask again.
      set({
        ...base,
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
      let asOfBlock: bigint | null | undefined;
      try {
        ({ asOfBlock } = await io.waitForIndexer(minedBlock));
      } catch {
        // The failure stands either way; fresher read models are only a bonus.
      }
      set({
        ...base,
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
      set({ ...base, phase: "error", hash, minedBlock, error: TX_REVERTED_MESSAGE });
      return false;
    }
    lastBlock = minedBlock;
    set({ ...base, phase: "indexing", hash, minedBlock });
    return true;
  };

  const start = !resume ? 0 : resume.phase === "unconfirmed" ? resume.stepIndex : todo.length;
  for (let i = start; i < todo.length; i++) {
    if (resume?.phase === "unconfirmed" && i === resume.stepIndex) {
      // The same transaction as before: ask the chain about it, never sign it again.
      if (!(await confirm(i, resume.hash))) {
        await invalidate();
        return false;
      }
      continue;
    }
    const step = todo[i]!;
    const base = baseOf(i);
    let sent: Hash;
    try {
      await assertNetwork();
      set({ ...base, phase: "simulating", hash: last.hash });
      // Simulation surfaces the revert reason before the user signs anything.
      const request = await io.simulate(
        { ...step.params, abi: [...step.params.abi, ...ALL_ERRORS] },
        account,
        chainId,
      );
      // The wallet may have switched chains while simulating (or between steps).
      await assertNetwork();
      set({ ...base, phase: "signing", hash: last.hash });
      sent = await io.write(request, chainId);
    } catch (error) {
      // Nothing of this step was sent; an earlier step's hash stays visible.
      set({ ...base, phase: "error", hash: last.hash, error: explainError(error).message });
      await invalidate();
      return false;
    }
    if (!(await confirm(i, sent))) {
      await invalidate();
      return false;
    }
  }

  if (resume?.phase === "unindexed") {
    set({ ...baseOf(resume.stepIndex), phase: "indexing", hash: resume.hash, minedBlock: lastBlock });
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
  };
}

/** Never used: a stand-in for a step whose params were not kept (after a reload). Resuming only
 *  looks the sent step up by its hash, so these are never simulated or sent. */
const unavailableStep = (label: string | undefined): TxStep => ({
  label: label ?? "",
  params: { abi: [], address: zeroAddress, functionName: "", args: [] },
});

/**
 * Picks a tracked transaction up again by its kept hash: the receipt (if the outcome was not
 * known yet), then the indexer wait. It never signs or sends. With `steps` (same page session)
 * the steps after it run as usual; without them (after a reload) they cannot be sent, and the
 * entry says so. Returns true when the looked-up step was mined as itself and nothing is left.
 */
export async function resumeEntry(
  io: TxIo,
  entry: TxState,
  steps: TxStep[] | undefined,
  onState: (state: TxState) => void,
): Promise<boolean> {
  const { hash, chainId, account, stepIndex, stepCount, minedBlock } = entry;
  if (!hash || chainId === undefined) return false;
  let phase: TxResume["phase"];
  if (entry.phase === "pending" || entry.phase === "unconfirmed") phase = "unconfirmed";
  else if ((entry.phase === "indexing" || entry.phase === "unindexed") && minedBlock !== undefined)
    phase = "unindexed";
  else return false;

  if (steps) {
    return runTxSteps(io, { account, chainId }, steps, onState, { phase, hash, stepIndex, minedBlock });
  }
  // Only the steps up to the sent one are known by their labels; the rest were never sent.
  const known = Array.from({ length: stepIndex + 1 }, (_, i) =>
    unavailableStep(i === stepIndex ? entry.stepLabel : undefined),
  );
  let last: TxState = entry;
  const report = (state: TxState) => {
    last = { ...state, stepCount };
    onState(last);
  };
  const ok = await runTxSteps(io, { account, chainId }, known, report, {
    phase,
    hash,
    stepIndex,
    minedBlock,
  });
  if (ok && stepIndex + 1 < stepCount) {
    report({ ...last, phase: "error", error: txStepsNotSentMessage(stepIndex + 1, stepCount) });
    return false;
  }
  return ok;
}
