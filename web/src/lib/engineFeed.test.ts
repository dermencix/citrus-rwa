import { describe, expect, it } from "vitest";

import { feedUrl, parseFeedMessage } from "./engineFeed";

describe("engine feed", () => {
  it("reads the engine's snapshot and events", () => {
    const snapshot = JSON.stringify({
      type: "snapshot",
      book: { lot_id: "1", last_seq: 7, bids: [], asks: [] },
    });
    expect(parseFeedMessage(snapshot)).toEqual({ type: "snapshot", lastSeq: 7 });
    const event = JSON.stringify({ type: "event", seq: 8, event: { type: "filled", amount: "1000" } });
    expect(parseFeedMessage(event)).toEqual({ type: "event", seq: 8, kind: "filled" });
  });

  it("ignores anything else", () => {
    expect(parseFeedMessage("not json")).toBeNull();
    expect(parseFeedMessage(JSON.stringify({ type: "other" }))).toBeNull();
    expect(parseFeedMessage(new ArrayBuffer(2))).toBeNull();
  });

  it("goes through the same origin's proxy", () => {
    expect(feedUrl({ protocol: "http:", host: "localhost:5173" }, 3)).toBe(
      "ws://localhost:5173/engine-ws?lot=3",
    );
    expect(feedUrl({ protocol: "https:", host: "x.test" }, 1)).toBe("wss://x.test/engine-ws?lot=1");
  });
});
