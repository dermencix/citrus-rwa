import {
  type Address,
  BaseError,
  ChainMismatchError,
  type Hash,
  HttpRequestError,
  WaitForTransactionReceiptTimeoutError,
  defineChain,
} from "viem";
import { describe, expect, it, vi } from "vitest";

import { simClockAbi } from "../generated/contracts";
import {
  TX_REVERTED_MESSAGE,
  StepDependencyError,
  TxReplacedError,
  explainError,
  txUnconfirmedMessage,
  txUnindexedMessage,
  wrongNetworkMessage,
} from "./errors";
import {
  type TxIo,
  type TxReceipt,
  type TxResume,
  type TxState,
  isResumable,
  remainingSteps,
  resumeEntry,
  resumeLabel,
  runTxSteps,
  settleUnindexed,
  stepStatesOf,
  txStep,
  txStepFrom,
} from "./useTx";
import { approvedForAll } from "./txChecks";
import type { ChainView } from "./chainState";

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
    // The receipt of the hash asked for (unless the fake receipt is a replacement).
    waitForReceipt: vi.fn(async (hash: Hash): Promise<TxReceipt> => ({
      ...receipt,
      transactionHash: receipt.replacement ? receipt.transactionHash : hash,
    })),
    waitForIndexer: vi.fn(async (block: bigint) => ({ indexed: true, asOfBlock: block })),
    invalidate: vi.fn(async () => {}),
    read: vi.fn(async (): Promise<unknown> => false),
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
    expect(io.waitForReceipt).toHaveBeenCalledWith(HASH, APP_CHAIN, expect.any(Number));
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
    expect(io.waitForReceipt).toHaveBeenCalledWith(HASH, APP_CHAIN, expect.any(Number));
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
});

describe("TxReplacedError", () => {
  it("has a Turkish message for each replacement that is not the original call", () => {
    expect(explainError(new TxReplacedError("cancelled")).message).toMatch(/iptal edildi/);
    expect(explainError(new TxReplacedError("replaced")).message).toMatch(/başka bir işlemle değiştirildi/);
  });
});

/** What `useTx().retry` passes: the kept state of the stopped run. */
const resumeFrom = (state: TxState): TxResume => {
  if (!isResumable(state)) throw new Error(`not resumable: ${state.phase}`);
  return { steps: stepStatesOf(state), minedBlock: state.minedBlock };
};

async function retry(io: TxIo, from: TxState, steps = [advance()]) {
  const states: TxState[] = [];
  const ok = await runTxSteps(
    io,
    { account: from.account, chainId: from.chainId ?? -1 },
    steps,
    (s) => states.push(s),
    resumeFrom(from),
  );
  return { ok, states, last: states.at(-1) };
}

describe("runTxSteps after an API or RPC outage", () => {
  it("keeps a mined transaction as mined-not-indexed when the API is unreachable", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForIndexer.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    io.invalidate.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const { ok, last } = await run(io);
    // The steps were mined: callers see success, and the state is neither stuck nor a failure.
    expect(ok).toBe(true);
    expect(last).toMatchObject({
      phase: "unindexed",
      hash: HASH,
      chainId: APP_CHAIN,
      account: ACCOUNT,
      minedBlock: 42n,
      asOfBlock: null,
      indexerLagging: true,
      error: txUnindexedMessage("Failed to fetch"),
    });
    expect(isResumable(last!)).toBe(true);
    expect(["simulating", "signing", "pending", "indexing"]).not.toContain(last?.phase);
  });

  it("reports an indexer that is only behind as mined-not-indexed too", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForIndexer.mockResolvedValueOnce({ indexed: false, asOfBlock: 40n });
    const { ok, last } = await run(io);
    expect(ok).toBe(true);
    expect(last).toMatchObject({ phase: "unindexed", hash: HASH, minedBlock: 42n, asOfBlock: 40n });
    expect(last?.error).toBeUndefined();
  });

  it("retries the indexer wait only: no simulation, signature or new transaction", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForIndexer.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const first = await run(io);
    io.simulate.mockClear();
    io.write.mockClear();
    io.waitForReceipt.mockClear();
    const again = await retry(io, first.last!);
    expect(again.ok).toBe(true);
    expect(io.simulate).not.toHaveBeenCalled();
    expect(io.write).not.toHaveBeenCalled();
    expect(io.waitForReceipt).not.toHaveBeenCalled();
    expect(io.waitForIndexer).toHaveBeenLastCalledWith(42n);
    expect(again.states.map((s) => s.phase)).toEqual(["indexing", "done"]);
    expect(again.last).toMatchObject({ phase: "done", hash: HASH, minedBlock: 42n, asOfBlock: 42n });
    expect(again.last?.indexerLagging).toBe(false);
  });

  it("keeps hash, chain and account when the receipt cannot be read, and does not call it a failure", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForReceipt.mockRejectedValueOnce(new Error("rpc down"));
    const { ok, last } = await run(io);
    expect(ok).toBe(false);
    expect(last).toMatchObject({
      phase: "unconfirmed",
      hash: HASH,
      chainId: APP_CHAIN,
      account: ACCOUNT,
      error: txUnconfirmedMessage("rpc down"),
    });
    expect(isResumable(last!)).toBe(true);
    expect(io.waitForIndexer).not.toHaveBeenCalled();
  });

  it("retries an unconfirmed transaction by its hash, without signing again, then continues", async () => {
    const io = fakeIo([APP_CHAIN]);
    const steps = [advance("Onay"), advance("İlan")];
    io.waitForReceipt.mockRejectedValueOnce(new Error("rpc down"));
    const first = await run(io, steps);
    expect(first.last).toMatchObject({ phase: "unconfirmed", stepIndex: 0, hash: HASH });
    expect(io.write).toHaveBeenCalledTimes(1);

    const again = await retry(io, first.last!, steps);
    expect(again.ok).toBe(true);
    // Step 1 is looked up by its kept hash (with a timeout); only step 2 is signed.
    expect(io.waitForReceipt).toHaveBeenNthCalledWith(2, HASH, APP_CHAIN, expect.any(Number));
    expect(io.write).toHaveBeenCalledTimes(2);
    expect(again.states[0]).toMatchObject({ phase: "pending", stepIndex: 0, hash: HASH });
    expect(again.last).toMatchObject({ phase: "done", stepIndex: 1, hash: HASH, minedBlock: 42n });
  });

  it("stays unconfirmed when the retry still cannot read the receipt", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForReceipt.mockRejectedValue(new Error("rpc down"));
    const first = await run(io);
    const again = await retry(io, first.last!);
    expect(again.ok).toBe(false);
    expect(again.last).toMatchObject({ phase: "unconfirmed", hash: HASH, account: ACCOUNT });
    expect(io.write).toHaveBeenCalledTimes(1);
  });

  it("fails only when the retry finds a revert or a cancel, with the mined hash", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForReceipt.mockRejectedValueOnce(new Error("rpc down"));
    const first = await run(io);
    io.waitForReceipt.mockResolvedValueOnce({ status: "reverted", blockNumber: 43n, transactionHash: HASH });
    const reverted = await retry(io, first.last!);
    expect(reverted.ok).toBe(false);
    expect(reverted.last).toMatchObject({
      phase: "error",
      hash: HASH,
      minedBlock: 43n,
      error: TX_REVERTED_MESSAGE,
    });

    io.waitForReceipt.mockResolvedValueOnce({
      status: "success",
      blockNumber: 43n,
      transactionHash: NEW_HASH,
      replacement: "cancelled",
    });
    const cancelled = await retry(io, first.last!);
    expect(cancelled.ok).toBe(false);
    expect(cancelled.last).toMatchObject({
      phase: "error",
      hash: NEW_HASH,
      chainId: APP_CHAIN,
      account: ACCOUNT,
    });
    expect(io.write).toHaveBeenCalledTimes(1);
  });

  it("keeps the replacement's hash when the indexer is unreachable after a cancel", async () => {
    const io = fakeIo([APP_CHAIN], {
      status: "success",
      blockNumber: 43n,
      transactionHash: NEW_HASH,
      replacement: "cancelled",
    });
    io.waitForIndexer.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const { ok, last } = await run(io);
    expect(ok).toBe(false);
    expect(last).toMatchObject({
      phase: "error",
      hash: NEW_HASH,
      error: new TxReplacedError("cancelled").message,
    });
  });

  it("keeps an earlier step's hash when a later step fails before sending", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.simulate
      .mockResolvedValueOnce({ request: "simulated" })
      .mockRejectedValueOnce(new Error("sim failed"));
    const { last } = await run(io, [advance("Onay"), advance("İlan")]);
    expect(last).toMatchObject({
      phase: "error",
      stepIndex: 1,
      hash: HASH,
      chainId: APP_CHAIN,
      account: ACCOUNT,
    });
  });
});

describe("outage messages", () => {
  it("explain an unreachable RPC and a receipt timeout in Turkish", () => {
    const http = new HttpRequestError({ url: "http://127.0.0.1:8545", details: "Failed to fetch" });
    expect(explainError(new BaseError("x", { cause: http })).message).toBe(
      "zincir düğümüne (RPC) ulaşılamadı",
    );
    const timeout = new WaitForTransactionReceiptTimeoutError({ hash: HASH });
    expect(explainError(timeout).message).toBe("zincirden zamanında yanıt alınamadı");
  });

  it("are Turkish and name the cause", () => {
    expect(txUnconfirmedMessage("HTTP request failed.")).toMatch(
      /sonucu öğrenilemedi \(HTTP request failed\.\)/,
    );
    expect(txUnindexedMessage("Failed to fetch")).toMatch(/API'ye ulaşılamadı \(Failed to fetch\)/);
  });
});

describe("settleUnindexed (follow-up after the indexer wait timed out)", () => {
  const chain = (asOfBlock: bigint | null, chainReset = false): ChainView => ({
    latest: { asOfBlock, asOfBlockHash: null, syncStatus: "synced", deploymentId: "31337:0x01" },
    deploymentId: "31337:0x01",
    chainReset,
  });

  it("turns an unindexed run into done once the read models reach its block", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForIndexer.mockResolvedValueOnce({ indexed: false, asOfBlock: 40n });
    const { last } = await run(io);
    expect(last).toMatchObject({ phase: "unindexed", minedBlock: 42n });
    expect(settleUnindexed(last!, chain(41n))).toBeNull();
    expect(settleUnindexed(last!, chain(43n))).toMatchObject({
      phase: "done",
      hash: HASH,
      minedBlock: 42n,
      asOfBlock: 43n,
      indexerLagging: false,
      error: undefined,
    });
  });

  it("also after the API was unreachable, but not across a chain reset or from other phases", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.waitForIndexer.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const { last } = await run(io);
    expect(settleUnindexed(last!, chain(42n))?.phase).toBe("done");
    expect(settleUnindexed(last!, chain(42n, true))).toBeNull();
    expect(settleUnindexed(last!, chain(null))).toBeNull();
    expect(settleUnindexed({ ...last!, phase: "unconfirmed" }, chain(99n))).toBeNull();
  });
});

describe("resumeEntry (a tracked entry after a reload: no steps, only the kept hash)", () => {
  const stored = (phase: TxState["phase"], extra: Partial<TxState> = {}): TxState => ({
    phase,
    stepIndex: 0,
    stepCount: 1,
    stepLabel: "Satışa çıkar",
    chainId: APP_CHAIN,
    account: ACCOUNT,
    hash: HASH,
    ...extra,
  });

  async function resume(io: TxIo, entry: TxState) {
    const states: TxState[] = [];
    const ok = await resumeEntry(io, entry, undefined, (s) => states.push(s));
    return { ok, states, last: states.at(-1) };
  }

  for (const phase of ["pending", "unconfirmed"] as const) {
    it(`a ${phase} entry: looks the receipt up by hash and finishes, never signs or sends`, async () => {
      const io = fakeIo([APP_CHAIN]);
      const { ok, last } = await resume(io, stored(phase));
      expect(ok).toBe(true);
      expect(io.write).not.toHaveBeenCalled();
      expect(io.simulate).not.toHaveBeenCalled();
      expect(io.walletChainId).not.toHaveBeenCalled();
      expect(io.waitForReceipt).toHaveBeenCalledWith(HASH, APP_CHAIN, expect.any(Number));
      expect(last).toMatchObject({ phase: "done", hash: HASH, minedBlock: 42n, account: ACCOUNT });
    });
  }

  it("an unindexed entry only waits for the indexer again", async () => {
    const io = fakeIo([APP_CHAIN]);
    const { ok, last } = await resume(io, stored("unindexed", { minedBlock: 42n }));
    expect(ok).toBe(true);
    expect(io.waitForReceipt).not.toHaveBeenCalled();
    expect(io.write).not.toHaveBeenCalled();
    expect(last).toMatchObject({ phase: "done", minedBlock: 42n });
  });

  it("a multi-step entry: the sent step is looked up, the unsent rest is reported, not sent", async () => {
    const io = fakeIo([APP_CHAIN]);
    const { ok, last } = await resume(io, stored("unconfirmed", { stepCount: 2, stepLabel: "SIM onayı" }));
    expect(ok).toBe(false);
    expect(io.write).not.toHaveBeenCalled();
    expect(last).toMatchObject({
      phase: "interrupted",
      stepIndex: 1,
      stepCount: 2,
      hash: HASH,
      minedBlock: 42n,
    });
    expect(last?.error).toMatch(/kalan 1 adım gönderilmedi/);
  });

  it("does nothing for entries without a hash or with a settled outcome", async () => {
    const io = fakeIo([APP_CHAIN]);
    expect((await resume(io, stored("signing", { hash: undefined }))).ok).toBe(false);
    expect((await resume(io, stored("done"))).ok).toBe(false);
    expect((await resume(io, stored("error"))).ok).toBe(false);
    expect(io.waitForReceipt).not.toHaveBeenCalled();
    expect(io.waitForIndexer).not.toHaveBeenCalled();
  });
});

describe("multi-step flows: step states and resume", () => {
  const H1: Hash = `0x${"11".repeat(32)}`;
  const H2: Hash = `0x${"22".repeat(32)}`;
  const MARKET = "0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512" as const;
  type StateStep = NonNullable<TxState["steps"]>[number];
  const flow = (approveOpts: Parameters<typeof txStep>[2] = false) => [
    txStep(
      "Pazaryerine onay",
      { abi: simClockAbi, address: CLOCK, functionName: "advanceTo", args: [1] },
      approveOpts,
    ),
    txStep("İlan ver", { abi: simClockAbi, address: CLOCK, functionName: "advanceTo", args: [2] }),
  ];
  /** First argument of every simulated call: which step was simulated (and then signed). */
  const calls = (io: ReturnType<typeof fakeIo>) =>
    io.simulate.mock.calls.map((c) => ((c as unknown[])[0] as { args: readonly unknown[] }).args[0]);

  async function resumeWith(io: TxIo, steps: StateStep[], fresh = flow(), minedBlock?: bigint) {
    const states: TxState[] = [];
    const ok = await runTxSteps(io, { account: ACCOUNT, chainId: APP_CHAIN }, fresh, (s) => states.push(s), {
      steps,
      minedBlock,
    });
    return { ok, states, last: states.at(-1) };
  }

  it("records every step with its state and hash", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.write.mockResolvedValueOnce(H1).mockResolvedValueOnce(H2);
    const { ok, last } = await run(io, flow());
    expect(ok).toBe(true);
    expect(last?.steps).toEqual([
      { label: "Pazaryerine onay", status: "done", hash: H1 },
      { label: "İlan ver", status: "done", hash: H2 },
    ]);
    expect(last).toMatchObject({ phase: "done", hash: H2, stepCount: 2 });
  });

  it("interrupted after step 1 was mined: resume runs only step 2", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.write.mockResolvedValueOnce(H2);
    const { ok, last } = await resumeWith(
      io,
      [
        { label: "Pazaryerine onay", status: "done", hash: H1 },
        { label: "İlan ver", status: "pending" },
      ],
      flow(),
      40n,
    );
    expect(ok).toBe(true);
    expect(io.write).toHaveBeenCalledTimes(1);
    expect(calls(io)).toEqual([2]);
    expect(io.waitForReceipt.mock.calls.map((c) => c[0])).toEqual([H2]);
    expect(last?.steps?.map((s) => s.status)).toEqual(["done", "done"]);
  });

  it("step 1 sent but unconfirmed: waits for its hash, then step 2, never re-sends step 1", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.write.mockResolvedValueOnce(H2);
    const { ok, states, last } = await resumeWith(io, [
      { label: "Pazaryerine onay", status: "sent", hash: H1 },
      { label: "İlan ver", status: "pending" },
    ]);
    expect(ok).toBe(true);
    expect(io.waitForReceipt.mock.calls.map((c) => c[0])).toEqual([H1, H2]);
    expect(io.write).toHaveBeenCalledTimes(1);
    expect(calls(io)).toEqual([2]);
    expect(states[0]).toMatchObject({ phase: "pending", stepIndex: 0, hash: H1 });
    expect(last?.steps).toEqual([
      { label: "Pazaryerine onay", status: "done", hash: H1 },
      { label: "İlan ver", status: "done", hash: H2 },
    ]);
  });

  it("a step already satisfied on chain (approval set elsewhere) is skipped and marked, not sent", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.read.mockResolvedValue(true); // isApprovedForAll(account, market)
    const check = approvedForAll({ abi: simClockAbi, address: CLOCK }, MARKET);
    const { ok, last } = await run(io, flow({ alreadyDone: check }));
    expect(ok).toBe(true);
    expect(io.read).toHaveBeenCalledWith(
      expect.objectContaining({ functionName: "isApprovedForAll", args: [ACCOUNT, MARKET] }),
      APP_CHAIN,
    );
    expect(io.write).toHaveBeenCalledTimes(1);
    expect(calls(io)).toEqual([2]);
    expect(last?.steps?.map((s) => s.status)).toEqual(["skipped", "done"]);
  });

  it("re-checks alreadyDone on resume: an approval given meanwhile is not sent again", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.read.mockResolvedValue(true);
    const check = approvedForAll({ abi: simClockAbi, address: CLOCK }, MARKET);
    const { ok, last } = await resumeWith(
      io,
      [
        { label: "Pazaryerine onay", status: "failed" },
        { label: "İlan ver", status: "pending" },
      ],
      flow({ alreadyDone: check }),
    );
    expect(ok).toBe(true);
    expect(calls(io)).toEqual([2]);
    expect(last?.steps?.map((s) => s.status)).toEqual(["skipped", "done"]);
  });

  it("step 2 failed, then retried: step 1 is not run again", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.write.mockResolvedValueOnce(H1);
    io.simulate
      .mockResolvedValueOnce({ request: "simulated" })
      .mockRejectedValueOnce(new Error("price moved"));
    const first = await run(io, flow());
    expect(first.last).toMatchObject({ phase: "error", stepIndex: 1, error: "price moved" });
    expect(first.last?.steps?.map((s) => s.status)).toEqual(["done", "failed"]);
    expect(isResumable(first.last!)).toBe(true);
    expect(remainingSteps(first.last!)).toBe(1);
    expect(resumeLabel(first.last!)).toBe("Kalan 1 adımı tamamla");

    io.simulate.mockClear();
    io.write.mockClear();
    io.write.mockResolvedValueOnce(H2);
    const again = await resumeWith(io, first.last!.steps!, flow(), first.last!.minedBlock);
    expect(again.ok).toBe(true);
    expect(calls(io)).toEqual([2]);
    expect(io.write).toHaveBeenCalledTimes(1);
    expect(again.last?.steps?.map((s) => s.status)).toEqual(["done", "done"]);
  });

  it("without the page's steps (after a reload) it stops as interrupted, with nothing sent", async () => {
    const io = fakeIo([APP_CHAIN]);
    const entry: TxState = {
      phase: "unconfirmed",
      stepIndex: 0,
      stepCount: 2,
      chainId: APP_CHAIN,
      account: ACCOUNT,
      hash: H1,
      steps: [
        { label: "Pazaryerine onay", status: "sent", hash: H1 },
        { label: "İlan ver", status: "pending" },
      ],
    };
    const states: TxState[] = [];
    const ok = await resumeEntry(io, entry, undefined, (s) => states.push(s));
    const last = states.at(-1)!;
    expect(ok).toBe(false);
    expect(io.write).not.toHaveBeenCalled();
    expect(last).toMatchObject({ phase: "interrupted", stepIndex: 1, hash: H1 });
    expect(last.steps?.map((s) => s.status)).toEqual(["done", "pending"]);
    expect(resumeLabel(last)).toBe("Kalan 1 adımı tamamla");
    expect(isResumable(last)).toBe(true);
  });

  it("a step built from an earlier step's receipt uses that result", async () => {
    const io = fakeIo([APP_CHAIN]);
    io.write.mockResolvedValueOnce(H1).mockResolvedValueOnce(H2);
    io.waitForReceipt.mockImplementation(async (hash: Hash) => ({
      status: "success",
      blockNumber: 42n,
      transactionHash: hash,
      logs: hash === H1 ? ([{}, {}, {}] as never) : [],
    }));
    const dependent = txStepFrom("Sonucu kullan", async (ctx) => {
      const receipt = await ctx.receipt(0);
      if (!receipt?.logs?.length) throw new StepDependencyError("ilan numarası");
      return {
        abi: simClockAbi,
        address: CLOCK,
        functionName: "advanceTo",
        args: [receipt.logs.length] as const,
      };
    });
    const { ok } = await run(io, [flow()[0]!, dependent]);
    expect(ok).toBe(true);
    expect(calls(io)).toEqual([1, 3]); // 3 = the number of logs in step 1's receipt
  });

  it("stops with a clear message when that earlier result is missing, instead of guessing", async () => {
    const io = fakeIo([APP_CHAIN]);
    const dependent = txStepFrom("Sonucu kullan", async (ctx) => {
      const receipt = await ctx.receipt(0);
      if (!receipt?.logs?.length) throw new StepDependencyError("ilan numarası");
      return { abi: simClockAbi, address: CLOCK, functionName: "advanceTo", args: [1] as const };
    });
    // Step 1 was already satisfied: nothing was sent, so there is no receipt to read.
    const { ok, last } = await run(io, [flow(true)[0]!, dependent]);
    expect(ok).toBe(false);
    expect(io.write).not.toHaveBeenCalled();
    expect(last).toMatchObject({
      phase: "error",
      stepIndex: 1,
      error: new StepDependencyError("ilan numarası").message,
    });
  });

  it("reads step states of records written before steps were tracked", () => {
    expect(
      stepStatesOf({ phase: "unconfirmed", stepIndex: 1, stepCount: 3, stepLabel: "İlan ver", hash: H2 }),
    ).toEqual([
      { label: "", status: "done" },
      { label: "İlan ver", status: "sent", hash: H2 },
      { label: "", status: "pending" },
    ]);
  });
});
