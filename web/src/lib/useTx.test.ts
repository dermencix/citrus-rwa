import { type Address, BaseError, ChainMismatchError, type Hash, defineChain } from "viem";
import { describe, expect, it, vi } from "vitest";

import { simClockAbi } from "../generated/contracts";
import { explainError, wrongNetworkMessage } from "./errors";
import { type TxIo, type TxState, runTxSteps, txStep } from "./useTx";

const APP_CHAIN = 31337;
const OTHER_CHAIN = 31338;
const ACCOUNT: Address = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8";
const CLOCK: Address = "0x5FbDB2315678afecb367f032d93F642f64180aa3";
const HASH: Hash = `0x${"ab".repeat(32)}`;

const advance = (label = "Günü ilerlet") =>
  txStep(label, { abi: simClockAbi, address: CLOCK, functionName: "advanceTo", args: [5] });

/** Fake wallet + chain; `chains` is what the wallet reports on each successive check. */
function fakeIo(chains: (number | undefined)[]) {
  let check = 0;
  const io = {
    walletChainId: vi.fn(async () => chains[Math.min(check++, chains.length - 1)]),
    simulate: vi.fn(async () => ({ request: "simulated" })),
    write: vi.fn(async () => HASH),
    waitForReceipt: vi.fn(async () => ({ status: "success" as const, blockNumber: 42n })),
    waitForIndexer: vi.fn(async () => ({ indexed: true, asOfBlock: 42n })),
    invalidate: vi.fn(async () => {}),
  } satisfies TxIo;
  return io;
}

async function run(io: TxIo, steps = [advance()]) {
  const states: TxState[] = [];
  const ok = await runTxSteps(io, { account: ACCOUNT, chainId: APP_CHAIN }, steps, (s) => states.push(s));
  return { ok, states, last: states.at(-1) };
}

describe("runTxSteps network guard", () => {
  it("never asks a wallet on another chain to sign", async () => {
    const io = fakeIo([OTHER_CHAIN]);
    const { ok, last } = await run(io);
    expect(ok).toBe(false);
    expect(io.simulate).not.toHaveBeenCalled();
    expect(io.write).not.toHaveBeenCalled();
    expect(last?.phase).toBe("error");
    expect(last?.error).toBe(wrongNetworkMessage(OTHER_CHAIN, APP_CHAIN));
    expect(io.invalidate).toHaveBeenCalled();
  });

  it("does not send when the wallet switches chains after the simulation", async () => {
    const io = fakeIo([APP_CHAIN, OTHER_CHAIN]);
    const { ok, states, last } = await run(io);
    expect(ok).toBe(false);
    expect(io.simulate).toHaveBeenCalledTimes(1);
    expect(io.write).not.toHaveBeenCalled();
    expect(states.map((s) => s.phase)).toEqual(["simulating", "error"]);
    expect(last?.error).toBe(wrongNetworkMessage(OTHER_CHAIN, APP_CHAIN));
  });

  it("stops a multi-step flow at the step where the chain changed", async () => {
    // step 1: before simulate, before sign; step 2: before simulate -> switched
    const io = fakeIo([APP_CHAIN, APP_CHAIN, OTHER_CHAIN]);
    const { ok, last } = await run(io, [advance("Onay"), advance("İlan")]);
    expect(ok).toBe(false);
    expect(io.write).toHaveBeenCalledTimes(1);
    expect(last).toMatchObject({ phase: "error", stepIndex: 1, stepLabel: "İlan" });
  });

  it("treats an unknown wallet chain as the wrong one", async () => {
    const io = fakeIo([undefined]);
    const { ok } = await run(io);
    expect(ok).toBe(false);
    expect(io.write).not.toHaveBeenCalled();
  });

  it("runs as before on the right chain and names the chain in every phase", async () => {
    const io = fakeIo([APP_CHAIN]);
    const { ok, states, last } = await run(io);
    expect(ok).toBe(true);
    expect(states.map((s) => s.phase)).toEqual(["simulating", "signing", "pending", "indexing", "done"]);
    expect(io.simulate).toHaveBeenCalledWith(
      expect.objectContaining({ functionName: "advanceTo" }),
      ACCOUNT,
      APP_CHAIN,
    );
    expect(io.write).toHaveBeenCalledWith({ request: "simulated" }, APP_CHAIN);
    expect(io.waitForReceipt).toHaveBeenCalledWith(HASH, APP_CHAIN);
    expect(io.waitForIndexer).toHaveBeenCalledWith(42n);
    expect(last).toMatchObject({
      phase: "done",
      hash: HASH,
      indexerLagging: false,
      minedBlock: 42n,
      asOfBlock: 42n,
    });
  });

  it("skips finished steps and reports a missing account", async () => {
    const io = fakeIo([APP_CHAIN]);
    const states: TxState[] = [];
    const ok = await runTxSteps(io, { account: undefined, chainId: APP_CHAIN }, [advance()], (s) =>
      states.push(s),
    );
    expect(ok).toBe(false);
    expect(states.at(-1)?.error).toBe("Önce bir hesap bağlayın");
    expect(io.walletChainId).not.toHaveBeenCalled();
  });
});

describe("explainError on chain mismatch", () => {
  it("turns viem's ChainMismatchError into the Turkish wrong-network message", () => {
    const chain = defineChain({
      id: APP_CHAIN,
      name: "Citrus Anvil",
      nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
      rpcUrls: { default: { http: ["http://127.0.0.1:8545"] } },
    });
    const error = new BaseError("send failed", {
      cause: new ChainMismatchError({ chain, currentChainId: OTHER_CHAIN }),
    });
    expect(explainError(error).message).toBe(wrongNetworkMessage(OTHER_CHAIN, APP_CHAIN));
  });
});
