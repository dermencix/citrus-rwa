import { describe, expect, it } from "vitest";

import { apiSessionStatus, assertApiSession } from "./apiSession";
import { ApiSessionError, apiSessionMessage, explainError } from "./errors";

const PRODUCER = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8";
const MEHMET = "0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc";

describe("apiSessionStatus", () => {
  it("is ok when the session belongs to the selected wallet", () => {
    expect(apiSessionStatus(PRODUCER, PRODUCER)).toEqual({ kind: "ok", address: PRODUCER });
    expect(() => assertApiSession(apiSessionStatus(PRODUCER, PRODUCER))).not.toThrow();
  });

  it("compares addresses case-insensitively", () => {
    // The API returns lower-case hex, wagmi checksummed addresses.
    expect(apiSessionStatus(PRODUCER.toLowerCase(), PRODUCER).kind).toBe("ok");
    expect(apiSessionStatus(PRODUCER, PRODUCER.toUpperCase().replace("0X", "0x")).kind).toBe("ok");
  });

  it("is stale when the session belongs to another account, and blocks the write", () => {
    const status = apiSessionStatus(PRODUCER.toLowerCase(), MEHMET);
    expect(status).toEqual({ kind: "stale", wallet: MEHMET, session: PRODUCER.toLowerCase() });
    expect(() => assertApiSession(status)).toThrow(ApiSessionError);
  });

  it("needs a session", () => {
    expect(apiSessionStatus(null, MEHMET)).toEqual({ kind: "none", wallet: MEHMET });
    expect(apiSessionStatus(undefined, MEHMET).kind).toBe("none");
    expect(() => assertApiSession(apiSessionStatus(null, MEHMET))).toThrow(ApiSessionError);
  });

  it("needs a wallet, even with a session", () => {
    expect(apiSessionStatus(PRODUCER, undefined)).toEqual({ kind: "no-wallet" });
    expect(() => assertApiSession(apiSessionStatus(PRODUCER, undefined))).toThrow(ApiSessionError);
  });
});

describe("apiSessionMessage", () => {
  it("names both accounts when the session is stale and says nothing was sent", () => {
    const message = apiSessionMessage({ kind: "stale", wallet: MEHMET, session: PRODUCER });
    expect(message).toContain("0x7099…79C8");
    expect(message).toContain("0x9965…A4dc");
    expect(message).toMatch(/İstek gönderilmedi/);
  });

  it("is what explainError shows for a blocked write", () => {
    const error = new ApiSessionError({ kind: "none", wallet: MEHMET });
    expect(explainError(error).message).toBe(apiSessionMessage({ kind: "none", wallet: MEHMET }));
    expect(explainError(new ApiSessionError({ kind: "no-wallet" })).message).toBe("Önce bir hesap bağlayın");
  });
});
