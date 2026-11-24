/**
 * The "marketable limit" shortcut of the trading terminal (M8.4, ADR-0012). It is not an order type
 * (ADR-0009 has limit orders only): it sends a limit order at the best opposite price plus a slippage
 * cap, valid for today only, and cancels in the engine whatever did not match at once.
 *
 * The flow is written against small functions (session, signature, API) so its failure paths are
 * testable without a wallet: no session means nothing is sent; a cancel that fails leaves the rest
 * in the book until the day ends, and the caller says so and offers the cancel again.
 */
import { BPS, BUY, PRICE_TICK, type Side } from "./spotOrder";

export const DEFAULT_CAP_BPS = 100n; // 1%
export const MAX_CAP_BPS = 1_000n; // 10%

/** The limit for a marketable order: a buy pays at most best·(1 + cap), cut down to the tick; a
 *  sell takes at least best·(1 − cap), rounded up to the tick. The cap never widens by rounding. */
export function marketableLimit(best: bigint, side: Side, capBps: bigint): bigint {
  if (best <= 0n) throw new Error("no opposite price");
  if (capBps < 0n || capBps > MAX_CAP_BPS) throw new Error("slippage cap out of range");
  if (side === BUY) {
    const max = (best * (BPS + capBps)) / BPS;
    return max - (max % PRICE_TICK);
  }
  const min = (best * (BPS - capBps) + BPS - 1n) / BPS; // ceil
  const up = min % PRICE_TICK === 0n ? min : min + PRICE_TICK - (min % PRICE_TICK);
  return up > 0n ? up : PRICE_TICK;
}

/** "%1" -> 100 bps; between 0 and 10%, at most two decimals. */
export function parseCapPercent(text: string): bigint {
  const t = text.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) throw new Error("Kayma sınırı yüzde olarak yazılır (ör. 1 ya da 0,5)");
  const [whole = "0", frac = ""] = t.split(".");
  const bps = BigInt(whole) * 100n + BigInt(frac.padEnd(2, "0"));
  if (bps > MAX_CAP_BPS) throw new Error("Kayma sınırı en çok %10");
  return bps;
}

type EngineEvent = Record<string, unknown>;

export interface ShortcutDeps {
  ensureSession: () => Promise<void>; // SIWE: the engine cancel needs it
  sign: () => Promise<{ order: unknown; signature: string }>;
  place: (signed: {
    order: unknown;
    signature: string;
  }) => Promise<{ order_hash: string; events: EngineEvent[] }>;
  cancel: (orderHash: string) => Promise<void>;
}

export type ShortcutResult =
  | { stage: "session"; error: unknown } // nothing was signed or sent
  | { stage: "done"; orderHash: string; filled: bigint; cancelled: bigint }
  | { stage: "rest"; orderHash: string; filled: bigint; resting: bigint; error: unknown };

export function filledOf(events: EngineEvent[]): bigint {
  return events.filter((e) => e.type === "filled").reduce((sum, e) => sum + BigInt(String(e.amount)), 0n);
}

export function restingOf(events: EngineEvent[]): bigint {
  const rested = events.find((e) => e.type === "rested");
  return rested ? BigInt(String(rested.remaining)) : 0n;
}

/** Session first (a rest must be cancellable), then sign, send, and cancel the rest. Errors of
 *  the signature or the API itself propagate: nothing rests then. */
export async function runShortcut(deps: ShortcutDeps): Promise<ShortcutResult> {
  try {
    await deps.ensureSession();
  } catch (error) {
    return { stage: "session", error };
  }
  const placed = await deps.place(await deps.sign());
  const filled = filledOf(placed.events);
  const resting = restingOf(placed.events);
  if (resting === 0n) return { stage: "done", orderHash: placed.order_hash, filled, cancelled: 0n };
  try {
    await deps.cancel(placed.order_hash);
  } catch (error) {
    return { stage: "rest", orderHash: placed.order_hash, filled, resting, error };
  }
  return { stage: "done", orderHash: placed.order_hash, filled, cancelled: resting };
}
