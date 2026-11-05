import { describe, expect, it } from "vitest";

import { buildSiweMessage } from "./siwe";

// The same text is parsed by backend/tests/unit/test_siwe.py::test_parses_message_built_by_web_app,
// so a format drift on either side breaks a test.
export const WEB_MESSAGE =
  "localhost:5173 wants you to sign in with your Ethereum account:\n" +
  "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65\n" +
  "\n" +
  "Citrus simülasyonuna giriş.\n" +
  "\n" +
  "URI: http://localhost:5173\n" +
  "Version: 1\n" +
  "Chain ID: 31337\n" +
  "Nonce: 0123456789abcdef0123456789abcdef\n" +
  "Issued At: 2026-11-05T12:00:00.000Z\n" +
  "Expiration Time: 2026-11-05T12:05:00.000Z";

describe("buildSiweMessage", () => {
  it("produces the EIP-4361 layout the backend parses", () => {
    expect(
      buildSiweMessage({
        domain: "localhost:5173",
        address: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65",
        statement: "Citrus simülasyonuna giriş.",
        uri: "http://localhost:5173",
        chainId: 31337,
        nonce: "0123456789abcdef0123456789abcdef",
        issuedAt: new Date("2026-11-05T12:00:00Z"),
        expirationTime: new Date("2026-11-05T12:05:00Z"),
      }),
    ).toBe(WEB_MESSAGE);
  });

  it("omits the statement block when there is none", () => {
    const text = buildSiweMessage({
      domain: "localhost:5173",
      address: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65",
      uri: "http://localhost:5173",
      chainId: 31337,
      nonce: "abcdefgh",
      issuedAt: new Date("2026-11-05T12:00:00Z"),
    });
    expect(text.split("\n").slice(1, 4)).toEqual([
      "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65",
      "",
      "URI: http://localhost:5173",
    ]);
  });
});
