import { describe, expect, it, vi } from "vitest";

import { marketableLimit, parseCapPercent, runShortcut, type ShortcutDeps } from "./marketable";
import { BUY, PRICE_TICK, SELL } from "./spotOrder";

const price = (cents: number) => BigInt(cents) * PRICE_TICK; // 0.01 SIM/kg ticks

describe("marketable limit", () => {
  it("a buy pays at most best + cap, cut down to the tick", () => {
    expect(marketableLimit(price(3100), BUY, 100n)).toBe(price(3131)); // 31.00 + 1% = 31.31
    expect(marketableLimit(price(2655), BUY, 100n)).toBe(price(2681)); // 26.8155 -> 26.81
    expect(marketableLimit(price(2500), BUY, 0n)).toBe(price(2500));
  });

  it("a sell takes at least best − cap, rounded up to the tick", () => {
    expect(marketableLimit(price(3100), SELL, 100n)).toBe(price(3069)); // 30.69
    expect(marketableLimit(price(2655), SELL, 100n)).toBe(price(2629)); // 26.2845 -> 26.29
    expect(marketableLimit(price(1), SELL, 1_000n)).toBe(price(1)); // never zero
  });

  it("never goes past the cap because of rounding", () => {
    for (let cents = 100; cents < 4000; cents += 37) {
      const best = price(cents);
      const buy = marketableLimit(best, BUY, 150n);
      const sell = marketableLimit(best, SELL, 150n);
      expect(buy * 10_000n).toBeLessThanOrEqual(best * 10_150n);
      expect(sell * 10_000n).toBeGreaterThanOrEqual(best * 9_850n);
      expect(buy % PRICE_TICK).toBe(0n);
      expect(sell % PRICE_TICK).toBe(0n);
    }
  });

  it("refuses a missing best price or a cap over 10%", () => {
    expect(() => marketableLimit(0n, BUY, 100n)).toThrow("opposite");
    expect(() => marketableLimit(price(100), BUY, 1_001n)).toThrow("cap");
  });
});

describe("slippage cap text", () => {
  it("reads percents", () => {
    expect(parseCapPercent("1")).toBe(100n);
    expect(parseCapPercent("0,5")).toBe(50n);
    expect(parseCapPercent(" 2.25 ")).toBe(225n);
    expect(() => parseCapPercent("11")).toThrow("en çok %10");
    expect(() => parseCapPercent("1,234")).toThrow("yüzde");
    expect(() => parseCapPercent("-1")).toThrow("yüzde");
  });
});

describe("the shortcut's flow", () => {
  const events = (filled: number, rested: number) => [
    ...(filled ? [{ type: "filled", amount: String(filled) }] : []),
    ...(rested ? [{ type: "rested", remaining: String(rested) }] : []),
  ];
  const deps = (over: Partial<ShortcutDeps> & { placed?: Record<string, unknown>[] } = {}): ShortcutDeps => ({
    ensureSession: vi.fn(async () => {}),
    sign: vi.fn(async () => ({ order: {}, signature: "0x" })),
    place: vi.fn(async () => ({ order_hash: "0xh", events: over.placed ?? events(2000, 1000) })),
    cancel: vi.fn(async () => {}),
    ...over,
  });

  it("cancels what did not match", async () => {
    const d = deps();
    expect(await runShortcut(d)).toEqual({
      stage: "done",
      orderHash: "0xh",
      filled: 2000n,
      cancelled: 1000n,
    });
    expect(d.cancel).toHaveBeenCalledWith("0xh");
  });

  it("does not cancel when everything matched", async () => {
    const d = deps({ placed: events(3000, 0) });
    expect(await runShortcut(d)).toMatchObject({ stage: "done", filled: 3000n, cancelled: 0n });
    expect(d.cancel).not.toHaveBeenCalled();
  });

  it("reports the rest when the cancel fails", async () => {
    const d = deps({ cancel: vi.fn(async () => Promise.reject(new Error("engine down"))) });
    expect(await runShortcut(d)).toMatchObject({ stage: "rest", filled: 2000n, resting: 1000n });
  });

  it("sends nothing without a session", async () => {
    const d = deps({ ensureSession: vi.fn(async () => Promise.reject(new Error("refused"))) });
    expect(await runShortcut(d)).toMatchObject({ stage: "session" });
    expect(d.sign).not.toHaveBeenCalled();
    expect(d.place).not.toHaveBeenCalled();
  });
});
