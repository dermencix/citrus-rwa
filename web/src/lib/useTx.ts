/**
 * The transaction lifecycle every write goes through (design doc M3):
 * simulate -> sign -> pending -> confirmed -> indexed, with decoded revert reasons.
 * Multi-step flows (approve, then list) run their steps in order and skip finished ones.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import type { Abi, Address, ContractFunctionArgs, ContractFunctionName, Hash } from "viem";
import { useConfig, useConnection } from "wagmi";
import { simulateContract, waitForTransactionReceipt, writeContract } from "wagmi/actions";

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
import { explainError } from "./errors";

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
type AnyWrite = { abi: Abi; address: Address; functionName: string; args: readonly unknown[] };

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

export function useTx() {
  const config = useConfig();
  const { address } = useConnection();
  const queryClient = useQueryClient();
  const [state, setState] = useState<TxState>({ phase: "idle", stepIndex: 0, stepCount: 0 });

  const run = useCallback(
    async (steps: TxStep[]): Promise<boolean> => {
      const todo = steps.filter((s) => !s.skip);
      if (!address) {
        setState({ phase: "error", stepIndex: 0, stepCount: todo.length, error: "Önce bir hesap bağlayın" });
        return false;
      }
      let lastBlock = 0n;
      for (const [i, step] of todo.entries()) {
        const base = { stepIndex: i, stepCount: todo.length, stepLabel: step.label };
        try {
          setState({ ...base, phase: "simulating" });
          // Simulation surfaces the revert reason before the user signs anything.
          const { request } = await simulateContract(config, {
            ...step.params,
            abi: [...step.params.abi, ...ALL_ERRORS],
            account: address,
          } as never);
          setState({ ...base, phase: "signing" });
          const hash = await writeContract(config, request as never);
          setState({ ...base, phase: "pending", hash });
          const receipt = await waitForTransactionReceipt(config, { hash });
          if (receipt.status !== "success") throw new Error("İşlem zincirde geri alındı (revert)");
          lastBlock = receipt.blockNumber;
          setState({ ...base, phase: "indexing", hash });
        } catch (error) {
          setState({ ...base, phase: "error", error: explainError(error).message });
          await queryClient.invalidateQueries();
          return false;
        }
      }
      const { indexed, asOfBlock } = await waitForIndexer(lastBlock);
      await queryClient.invalidateQueries();
      setState((s) => ({ ...s, phase: "done", indexerLagging: !indexed, minedBlock: lastBlock, asOfBlock }));
      return true;
    },
    [address, config, queryClient],
  );

  const reset = useCallback(() => setState({ phase: "idle", stepIndex: 0, stepCount: 0 }), []);
  const busy = ["simulating", "signing", "pending", "indexing"].includes(state.phase);

  return { state, run, reset, busy };
}
