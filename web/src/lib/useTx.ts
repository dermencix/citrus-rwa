/**
 * The transaction lifecycle every write goes through (design doc M3):
 * simulate -> sign -> pending -> confirmed -> indexed, with decoded revert reasons.
 * Multi-step flows (approve, then list) run their steps in order and skip finished ones.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type { Abi, Address, ContractFunctionArgs, ContractFunctionName, Hash } from "viem";
import { useConfig, useConnection } from "wagmi";
import { getConnection, simulateContract, waitForTransactionReceipt, writeContract } from "wagmi/actions";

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
import { useAppConfig } from "./config";
import { TxReplacedError, WrongNetworkError, explainError } from "./errors";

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
 * simulating: dry run against current chain state
 * signing:    waiting for the wallet
 * pending:    sent, waiting to be mined
 * indexing:   mined, waiting for the indexer so read models are fresh
 * done:       all steps mined (and indexed unless `indexerLagging`)
 */
export type TxPhase = "idle" | "simulating" | "signing" | "pending" | "indexing" | "done" | "error";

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
  hash?: Hash;
  error?: string;
  /** `done` but the indexer did not catch up in time (is `citrus index --follow` running?). */
  indexerLagging?: boolean;
  /** Block of the last mined step, and the block the read models reached (when lagging). */
  minedBlock?: bigint;
  asOfBlock?: bigint | null;
};

const INDEXER_TIMEOUT_MS = 20_000;

/** Waits until the read models include `block`; returns the block they reached. */
async function waitForIndexer(block: bigint): Promise<{ indexed: boolean; asOfBlock: bigint | null }> {
  const deadline = Date.now() + INDEXER_TIMEOUT_MS;
  let asOfBlock: bigint | null = null;
  while (Date.now() < deadline) {
    const { data } = await api.GET("/indexer/status");
    asOfBlock = data?.as_of_block != null ? BigInt(data.as_of_block) : null;
    if (asOfBlock !== null && asOfBlock >= block) return { indexed: true, asOfBlock };
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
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
  /** Receipt of the transaction that took the nonce: `replacement` is set when it is not `hash`. */
  waitForReceipt: (hash: Hash, chainId: number) => Promise<TxReceipt>;
  waitForIndexer: (block: bigint) => Promise<{ indexed: boolean; asOfBlock: bigint | null }>;
  invalidate: () => Promise<void>;
};

/**
 * Runs the steps against `chainId` (the app's chain from GET /config). Every phase names that
 * chain explicitly, and the wallet's chain is checked before simulating and again right before
 * each signature: a wallet on another chain is never asked to sign.
 */
export async function runTxSteps(
  io: TxIo,
  { account, chainId }: { account: Address | undefined; chainId: number },
  steps: TxStep[],
  onState: (state: TxState) => void,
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
  let lastBlock = 0n;
  let last: TxState = { phase: "idle", stepIndex: 0, stepCount: todo.length };
  const set = (state: TxState) => {
    last = state;
    onState(state);
  };
  for (const [i, step] of todo.entries()) {
    const base = { stepIndex: i, stepCount: todo.length, stepLabel: step.label };
    try {
      await assertNetwork();
      set({ ...base, phase: "simulating" });
      // Simulation surfaces the revert reason before the user signs anything.
      const request = await io.simulate(
        { ...step.params, abi: [...step.params.abi, ...ALL_ERRORS] },
        account,
        chainId,
      );
      // The wallet may have switched chains while simulating (or between steps).
      await assertNetwork();
      set({ ...base, phase: "signing" });
      const sent = await io.write(request, chainId);
      set({ ...base, phase: "pending", hash: sent });
      const receipt = await io.waitForReceipt(sent, chainId);
      // From here on everything follows the transaction that was mined, which after a speed-up,
      // cancel or replace in the wallet is not the one we sent.
      const hash = receipt.transactionHash;
      if (receipt.replacement === "cancelled" || receipt.replacement === "replaced") {
        // The mined transaction is something else, which may still have changed state: refresh
        // the read models up to it, but never count it as this step's success.
        const { asOfBlock } = await io.waitForIndexer(receipt.blockNumber);
        set({
          ...base,
          phase: "error",
          hash,
          error: explainError(new TxReplacedError(receipt.replacement)).message,
          minedBlock: receipt.blockNumber,
          asOfBlock,
        });
        await io.invalidate();
        return false;
      }
      if (receipt.status !== "success") throw new Error("İşlem zincirde geri alındı (revert)");
      lastBlock = receipt.blockNumber;
      set({ ...base, phase: "indexing", hash });
    } catch (error) {
      set({ ...base, phase: "error", hash: last.hash, error: explainError(error).message });
      await io.invalidate();
      return false;
    }
  }
  const { indexed, asOfBlock } = await io.waitForIndexer(lastBlock);
  await io.invalidate();
  set({ ...last, phase: "done", indexerLagging: !indexed, minedBlock: lastBlock, asOfBlock });
  return true;
}

export function useTx() {
  const config = useConfig();
  const { address } = useConnection();
  const chainId = useAppConfig().config.chain_id;
  const queryClient = useQueryClient();
  const [state, setState] = useState<TxState>({ phase: "idle", stepIndex: 0, stepCount: 0 });

  const run = useCallback(
    (steps: TxStep[]): Promise<boolean> => {
      const io: TxIo = {
        walletChainId: async () => {
          const { connector, chainId: connected } = getConnection(config);
          return connector ? await connector.getChainId() : connected;
        },
        simulate: async (params, account, chainId) =>
          (await simulateContract(config, { ...params, account, chainId } as never)).request,
        // chainId makes viem check the wallet's chain once more as part of sending.
        write: (request, chainId) => writeContract(config, { ...(request as object), chainId } as never),
        waitForReceipt: async (hash, chainId) => {
          let replacement: ReplacementReason | undefined;
          const receipt = await waitForTransactionReceipt(config, {
            hash,
            chainId,
            onReplaced: ({ reason }: { reason: ReplacementReason }) => {
              replacement = reason;
            },
          } as never);
          return { ...receipt, replacement };
        },
        waitForIndexer,
        invalidate: () => queryClient.invalidateQueries(),
      };
      return runTxSteps(io, { account: address, chainId }, steps, setState);
    },
    [address, chainId, config, queryClient],
  );

  const reset = useCallback(() => setState({ phase: "idle", stepIndex: 0, stepCount: 0 }), []);
  const busy = ["simulating", "signing", "pending", "indexing"].includes(state.phase);

  return { state, run, reset, busy };
}
