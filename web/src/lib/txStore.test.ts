import { describe, expect, it } from "vitest";

import {
  TX_STORE_LIMIT,
  type TxEntry,
  TxStore,
  deserializeEntries,
  entryPhase,
  serializeEntries,
  storageKey,
  unfinishedCount,
} from "./txStore";

const HASH = `0x${"ab".repeat(32)}` as const;
const ACCOUNT = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8" as const;
const SCOPE = { chainId: 31337, deploymentId: "31337:0x01" };

/** A Map behind the Storage interface (the page's localStorage in the app). */
class MemoryStorage {
  readonly map = new Map<string, string>();
  get length() {
    return this.map.size;
  }
  key(i: number) {
    return [...this.map.keys()][i] ?? null;
  }
  getItem(k: string) {
    return this.map.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.map.set(k, v);
  }
  removeItem(k: string) {
    this.map.delete(k);
  }
}

function newStore(storage = new MemoryStorage()) {
  let clock = 1_000;
  return { store: new TxStore(storage, () => clock++), storage };
}

const sent = (phase: TxEntry["phase"], extra: Partial<TxEntry> = {}) => ({
  phase,
  stepIndex: 0,
  stepCount: 1,
  stepLabel: "Satışa çıkar",
  chainId: 31337,
  account: ACCOUNT,
  hash: HASH,
  ...extra,
});

describe("TxStore", () => {
  it("adds and updates entries, newest first, keeping title, path and creation time", () => {
    const { store } = newStore();
    const first = store.start({ title: "Gün 101", path: "/admin", stepCount: 1 });
    const second = store.start({ title: "Satışa çıkar", path: "/trees/1", stepCount: 1 });
    expect(store.getEntries().map((e) => e.id)).toEqual([second, first]);

    const before = store.get(second)!;
    store.update(second, sent("pending"));
    store.update(second, sent("done", { minedBlock: 42n, asOfBlock: 42n }));
    const after = store.get(second)!;
    expect(after).toMatchObject({
      phase: "done",
      hash: HASH,
      minedBlock: 42n,
      title: "Satışa çıkar",
      path: "/trees/1",
    });
    expect(after.createdAt).toBe(before.createdAt);
    expect(after.updatedAt).toBeGreaterThan(before.updatedAt);
  });

  it("keeps at most the limit", () => {
    const { store } = newStore();
    for (let i = 0; i < TX_STORE_LIMIT + 5; i++) store.start({ title: `#${i}`, path: "/", stepCount: 1 });
    expect(store.getEntries()).toHaveLength(TX_STORE_LIMIT);
    expect(store.getEntries()[0]?.title).toBe(`#${TX_STORE_LIMIT + 4}`);
  });

  it("clears finished entries and keeps unfinished ones", () => {
    const { store } = newStore();
    const done = store.start({ title: "a", path: "/", stepCount: 1 });
    const open = store.start({ title: "b", path: "/", stepCount: 1 });
    store.update(done, sent("done"));
    store.update(open, sent("unconfirmed"));
    store.clearFinished();
    expect(store.getEntries().map((e) => e.id)).toEqual([open]);
  });
});

describe("persistence", () => {
  it("round-trips entries with their bigints through storage", () => {
    const storage = new MemoryStorage();
    const a = newStore(storage).store;
    a.setScope(SCOPE);
    const id = a.start({ title: "Satışa çıkar", path: "/trees/1", stepCount: 1 });
    a.update(id, sent("unindexed", { minedBlock: 2n ** 60n, asOfBlock: null, indexerLagging: true }));

    const b = newStore(storage).store; // a reload
    const loaded = b.setScope(SCOPE);
    expect(loaded).toHaveLength(1);
    expect(b.get(id)).toMatchObject({
      phase: "unindexed",
      hash: HASH,
      account: ACCOUNT,
      chainId: 31337,
      minedBlock: 2n ** 60n,
      asOfBlock: null,
      title: "Satışa çıkar",
      path: "/trees/1",
    });
  });

  it("stores only sent entries (with a hash)", () => {
    const { store, storage } = newStore();
    store.setScope(SCOPE);
    store.start({ title: "rejected before sending", path: "/", stepCount: 1 });
    const id = store.start({ title: "sent", path: "/", stepCount: 1 });
    store.update(id, sent("pending"));
    expect(deserializeEntries(storage.getItem(storageKey(SCOPE))).map((e) => e.title)).toEqual(["sent"]);
  });

  it("survives corrupt storage", () => {
    expect(deserializeEntries("{not json")).toEqual([]);
    expect(deserializeEntries(JSON.stringify({ a: 1 }))).toEqual([]);
    expect(deserializeEntries(serializeEntries([]))).toEqual([]);
  });
});

describe("deployment scope", () => {
  it("another deployment starts empty and drops the old deployment's record", () => {
    const storage = new MemoryStorage();
    const a = newStore(storage).store;
    a.setScope(SCOPE);
    a.update(a.start({ title: "old", path: "/", stepCount: 1 }), sent("pending"));

    const b = newStore(storage).store; // reload after dev-reset
    const other = { chainId: 31337, deploymentId: "31337:0x02" };
    expect(b.setScope(other)).toEqual([]);
    expect(b.getEntries()).toEqual([]);
    expect(storage.getItem(storageKey(SCOPE))).toBeNull();
  });

  it("a deployment change while the page is open hides old entries and persists nothing more", () => {
    const { store, storage } = newStore();
    store.setScope(SCOPE);
    store.update(store.start({ title: "old", path: "/", stepCount: 1 }), sent("unconfirmed"));
    const saved = storage.getItem(storageKey(SCOPE));

    store.setScope({ chainId: 31337, deploymentId: "31337:0x02" });
    expect(store.chainReset).toBe(true);
    expect(store.getEntries()).toEqual([]);
    // New writes still show (in memory) but are not stored under any key.
    const id = store.start({ title: "after reset", path: "/", stepCount: 1 });
    store.update(id, sent("pending"));
    expect(store.getEntries().map((e) => e.title)).toEqual(["after reset"]);
    expect(storage.getItem(storageKey(SCOPE))).toBe(saved);
    expect(storage.map.size).toBe(1);
  });
});

describe("unfinishedCount (header badge)", () => {
  it("counts in-flight and unresolved entries, not finished ones", () => {
    const { store } = newStore();
    const phases: TxEntry["phase"][] = ["signing", "pending", "unconfirmed", "unindexed", "done", "error"];
    for (const phase of phases)
      store.update(store.start({ title: phase, path: "/", stepCount: 1 }), sent(phase));
    const replaced = store.start({ title: "cancelled", path: "/", stepCount: 1 });
    store.update(replaced, sent("error", { replaced: "cancelled" }));
    expect(entryPhase(store.get(replaced)!)).toBe("replaced");
    expect(unfinishedCount(store.getEntries())).toBe(4);
  });
});
