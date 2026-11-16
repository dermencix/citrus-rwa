import { describe, expect, it } from "vitest";

import { advance, type ChainState, type ChainView, parseChainState } from "./chainState";

const headers = (h: Record<string, string>) => new Headers(h);
const state = (deploymentId: string | null, asOfBlock: bigint | null = 1n): ChainState => ({
  asOfBlock,
  asOfBlockHash: null,
  syncStatus: "synced",
  deploymentId,
});
const fresh: ChainView = { latest: null, deploymentId: null, chainReset: false };

describe("parseChainState", () => {
  it("reads the headers of a database read", () => {
    expect(
      parseChainState(
        headers({
          "X-Citrus-As-Of-Block": "120",
          "X-Citrus-As-Of-Block-Hash": "0xab",
          "X-Citrus-Sync-Status": "synced",
          "X-Citrus-Deployment": "31337:0x01",
        }),
      ),
    ).toEqual({ asOfBlock: 120n, asOfBlockHash: "0xab", syncStatus: "synced", deploymentId: "31337:0x01" });
  });

  it("nothing indexed yet: no block, no deployment", () => {
    expect(parseChainState(headers({ "X-Citrus-Sync-Status": "empty" }))).toEqual({
      asOfBlock: null,
      asOfBlockHash: null,
      syncStatus: "empty",
      deploymentId: null,
    });
  });

  it("ignores responses without chain state", () => {
    expect(parseChainState(headers({}))).toBeNull();
    expect(parseChainState(headers({ "X-Citrus-Sync-Status": "bogus" }))).toBeNull();
  });
});

describe("advance", () => {
  it("keeps the first deployment and flags another one for good", () => {
    let view = advance(fresh, state(null));
    expect(view.deploymentId).toBeNull();
    view = advance(view, state("31337:0x01"));
    expect(view).toMatchObject({ deploymentId: "31337:0x01", chainReset: false });
    view = advance(view, state("31337:0x02", 3n));
    expect(view).toMatchObject({ deploymentId: "31337:0x01", chainReset: true });
    expect(view.latest?.asOfBlock).toBe(3n);
    view = advance(view, state("31337:0x01"));
    expect(view.chainReset).toBe(true);
  });

  it("a response before the indexer recorded the deployment is not a reset", () => {
    const view = advance(advance(fresh, state("31337:0x01")), state(null));
    expect(view.chainReset).toBe(false);
  });
});
