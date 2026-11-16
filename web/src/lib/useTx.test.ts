import { type Address, BaseError, ChainMismatchError, type Hash, defineChain } from "viem";
import { describe, expect, it, vi } from "vitest";

import { simClockAbi } from "../generated/contracts";
import { TxReplacedError, explainError, wrongNetworkMessage } from "./errors";
import { type TxIo, type TxReceipt, type TxState, runTxSteps, txStep } from "./useTx";

const APP_CHAIN = 31337;
const OTHER_CHAIN = 31338;
const ACCOUNT: Address = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8";
const CLOCK: Address = "0x5FbDB2315678afecb367f032d93F642f64180aa3";
const HASH: Hash = `0x${"ab".repeat(32)}`;
const NEW_HASH: Hash = `0x${"cd".repeat(32)}`;

const advance = (label = "Günü ilerlet") =>
  txStep(label, { abi: simClockAbi, address: CLOCK, functionName: "advanceTo", args: [5] });

/** Fake wallet + chain; `chains` is what the wallet reports on each successive check. */
function fakeIo(
  chains: (number | undefined)[],
  receipt: TxReceipt = { status: "success", blockNumber: 42n, transactionHash: HASH },
) {
  let check = 0;
  const io = {
    walletChainId: vi.fn(async () => chains[Math.min(check++, chains.length - 1)]),
    simulate: vi.fn(async () => ({ request: "simulated" })),
    write: vi.fn(async () => HASH),
    waitForReceipt: vi.fn(async (): Promise<TxReceipt> => receipt),
    waitForIndexer: vi.fn(async (block: bigint) => ({ indexed: true, asOfBlock: block })),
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

describe("runTxSteps wallet replacements", () => {
  const replacedBy = (replacement: TxReceipt["replacement"]): TxReceipt => ({
    status: "success",
    blockNumber: 43n,
    transactionHash: NEW_HASH,
    replacement,
  });

  it("follows a repriced (sped-up) transaction to success with its new hash and block", async () => {
    const io = fakeIo([APP_CHAIN], replacedBy("repriced"));
    const { ok, states, last } = await run(io);
    expect(ok).toBe(true);
    expect(states.map((s) => s.phase)).toEqual(["simulating", "signing", "pending", "indexing", "done"]);
    expect(states[2]?.hash).toBe(HASH);
    expect(io.waitForReceipt).toHaveBeenCalledWith(HASH, APP_CHAIN);
    expect(io.waitForIndexer).toHaveBeenCalledWith(43n);
    expect(last).toMatchObject({ phase: "done", hash: NEW_HASH, minedBlock: 43n, asOfBlock: 43n });
  });

  for (const reason of ["cancelled", "replaced"] as const) {
    it(`never counts a ${reason} transaction as success, and shows the mined one`, async () => {
      const io = fakeIo([APP_CHAIN], replacedBy(reason));
      const { ok, states, last } = await run(io, [advance("Onay"), advance("İlan")]);
      expect(ok).toBe(false);
      expect(states.map((s) => s.phase)).toEqual(["simulating", "signing", "pending", "error"]);
      expect(states.some((s) => s.phase === "done" || s.phase === "indexing")).toBe(false);
      // The second step is not attempted.
      expect(io.write).toHaveBeenCalledTimes(1);
      // The replacement may have changed state: read models are refreshed up to its block.
      expect(io.waitForIndexer).toHaveBeenCalledWith(43n);
      expect(io.invalidate).toHaveBeenCalled();
      expect(last).toMatchObject({
        phase: "error",
        stepIndex: 0,
        hash: NEW_HASH,
        minedBlock: 43n,
        asOfBlock: 43n,
        error: new TxReplacedError(reason).message,
      });
    });
  }

  it("keeps the sent hash on an error after sending", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForReceipt.mockRejectedValueOnce(new Error("rpc down"));
    const { last } = await run(io);
    expect(last).toMatchObject({ phase: "error", hash: HASH, error: "rpc down" });
  });
});

describe("TxReplacedError", () => {
  it("has a Turkish message for each replacement that is not the original call", () => {
    expect(explainError(new TxReplacedError("cancelled")).message).toMatch(/iptal edildi/);
    expect(explainError(new TxReplacedError("replaced")).message).toMatch(/başka bir işlemle değiştirildi/);
  });
});
