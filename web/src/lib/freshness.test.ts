import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type ChainView, recordResponse } from "./chainState";
import { INDEXER_STATUS_KEY, isRefreshable, nextRefresh, startFreshness } from "./freshness";

const DEPLOY = "31337:0x01";

const view = (asOfBlock: bigint | null, chainReset = false): ChainView => ({
  latest: { asOfBlock, asOfBlockHash: null, syncStatus: "synced", deploymentId: DEPLOY },
  deploymentId: DEPLOY,
  chainReset,
});

/** A response as the API sends it: chain-state headers on every database read. */
const respond = (block: number, deployment = DEPLOY) =>
  recordResponse(
    new Response(null, {
      headers: {
        "X-Citrus-Sync-Status": "synced",
        "X-Citrus-As-Of-Block": String(block),
        "X-Citrus-Deployment": deployment,
      },
    }),
  );

describe("nextRefresh", () => {
  it("takes the first block seen as the page's starting point, without refreshing", () => {
    expect(nextRefresh(null, view(10n))).toEqual({ refresh: false, watermark: 10n });
    expect(nextRefresh(null, view(null))).toEqual({ refresh: false, watermark: null });
  });

  it("refreshes once per advance", () => {
    let step = nextRefresh(10n, view(11n));
    expect(step).toEqual({ refresh: true, watermark: 11n });
    // The refetched queries report the same block: nothing more.
    step = nextRefresh(step.watermark, view(11n));
    expect(step).toEqual({ refresh: false, watermark: 11n });
  });

  it("ignores no advance and an older block arriving late", () => {
    expect(nextRefresh(10n, view(10n))).toEqual({ refresh: false, watermark: 10n });
    expect(nextRefresh(10n, view(9n))).toEqual({ refresh: false, watermark: 10n });
  });

  it("never refreshes after a chain reset (the banner asks for a reload)", () => {
    expect(nextRefresh(10n, view(50n, true))).toEqual({ refresh: false, watermark: 10n });
  });
});

describe("isRefreshable", () => {
  it("is every read model query except the indexer status", () => {
    expect(isRefreshable(["api", "clock"])).toBe(true);
    expect(isRefreshable(["api", "trees", 1])).toBe(true);
    expect(isRefreshable([...INDEXER_STATUS_KEY])).toBe(false);
    expect(isRefreshable(["readContracts", {}])).toBe(false);
  });
});

describe("startFreshness", () => {
  let stop: (() => void) | undefined;
  afterEach(() => stop?.());

  function setup() {
    const client = new QueryClient();
    // Seed queries as the page has them (no observers: invalidation marks them, refetches none).
    client.setQueryData(["api", "clock"], { day: 100 });
    client.setQueryData(["api", "seasons"], []);
    client.setQueryData([...INDEXER_STATUS_KEY], { as_of_block: 10 });
    const invalidate = vi.spyOn(client, "invalidateQueries");
    stop = startFreshness(client);
    const invalidated = () => ({
      clock: client.getQueryState(["api", "clock"])?.isInvalidated,
      seasons: client.getQueryState(["api", "seasons"])?.isInvalidated,
      status: client.getQueryState([...INDEXER_STATUS_KEY])?.isInvalidated,
    });
    return { client, invalidate, invalidated };
  }

  // One test drives the module's chain view through a whole page life: the view is global.
  it("invalidates the API queries once per block advance, never the status query, not after a reset", () => {
    const { invalidate, invalidated } = setup();
    respond(10);
    respond(10);
    expect(invalidate).not.toHaveBeenCalled();

    respond(12); // the status poll sees the indexer move on
    expect(invalidate).toHaveBeenCalledTimes(1);
    expect(invalidated()).toEqual({ clock: true, seasons: true, status: false });

    respond(12); // refetched queries come back at the same block
    respond(11); // a slow, older response
    expect(invalidate).toHaveBeenCalledTimes(1);

    respond(13);
    expect(invalidate).toHaveBeenCalledTimes(2);

    respond(2, "31337:0x02"); // dev-reset: another deployment
    respond(30, "31337:0x02");
    expect(invalidate).toHaveBeenCalledTimes(2);
  });
});
