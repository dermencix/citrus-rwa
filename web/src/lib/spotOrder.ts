/**
 * Spot exchange orders (ADR-0009): the EIP-712 struct the wallet signs, the JSON the API takes, and
 * how much SIM or lot grams an order needs approved. The commitment rules mirror the API's
 * (`backend/citrus/exchange/checks.py`): this order plus the trader's open orders on the same side
 * and its matched fills not settled yet; a buy also reserves the taker fee. Integers only.
 */
import type { Address } from "viem";

import type { S } from "./api";
import { simPerKgToWeiPerGram } from "./units";

export const BUY = 0;
export const SELL = 1;
export type Side = typeof BUY | typeof SELL;

/** 0.01 SIM/kg in SIM-wei per gram (`CitrusSpotSettlement.PRICE_TICK`). */
export const PRICE_TICK = 10n ** 13n;
export const MIN_ORDER_GRAMS = 1000n;
export const BPS = 10_000n;
/** The taker fee the API assumes (`exchange_fee_bps`; 1% in DeployLocal). */
export const FEE_BPS = 100n;

export const ORDER_TYPES = {
  Order: [
    { name: "trader", type: "address" },
    { name: "side", type: "uint8" },
    { name: "lotId", type: "uint256" },
    { name: "amount", type: "uint256" },
    { name: "pricePerGram", type: "uint256" },
    { name: "validUntilDay", type: "uint32" },
    { name: "epoch", type: "uint64" },
    { name: "salt", type: "uint256" },
    { name: "postOnly", type: "bool" },
  ],
} as const;

export interface SpotOrder {
  trader: Address;
  side: Side;
  lotId: bigint;
  amount: bigint; // grams
  pricePerGram: bigint; // SIM-wei
  validUntilDay: number;
  epoch: bigint;
  salt: bigint;
  postOnly: boolean;
}

export function orderDomain(chainId: number, contract: Address) {
  return { name: "CitrusSpotSettlement", version: "1", chainId, verifyingContract: contract } as const;
}

/** A random 256-bit salt: two otherwise identical orders get different hashes. */
export function newSalt(
  random: (bytes: Uint8Array) => Uint8Array = (b) => crypto.getRandomValues(b),
): bigint {
  const bytes = random(new Uint8Array(32));
  return bytes.reduce((acc, b) => (acc << 8n) | BigInt(b), 0n);
}

/** The body the API takes (`SpotOrderIn`): camelCase, wide integers as decimal strings. */
export function toApiOrder(o: SpotOrder): S["SpotOrderIn"] {
  return {
    trader: o.trader.toLowerCase(),
    side: o.side,
    lotId: o.lotId.toString(),
    amount: o.amount.toString(),
    pricePerGram: o.pricePerGram.toString(),
    validUntilDay: o.validUntilDay,
    epoch: o.epoch.toString(),
    salt: o.salt.toString(),
    postOnly: o.postOnly,
  };
}

/** An order as the API lists it, back to the signed struct (for `cancel(Order)` on chain). */
export function fromApiOrder(o: S["SpotOrderOut"]): SpotOrder {
  return {
    trader: o.trader as Address,
    side: o.side === BUY ? BUY : SELL,
    lotId: BigInt(o.lot_id),
    amount: BigInt(o.amount),
    pricePerGram: BigInt(o.price_per_gram),
    validUntilDay: o.valid_until_day,
    epoch: BigInt(o.epoch),
    salt: BigInt(o.salt),
    postOnly: o.post_only,
  };
}

/** The contract's tuple for `cancel(Order)`. */
export function orderTuple(o: SpotOrder) {
  return {
    trader: o.trader,
    side: o.side,
    lotId: o.lotId,
    amount: o.amount,
    pricePerGram: o.pricePerGram,
    validUntilDay: o.validUntilDay,
    epoch: o.epoch,
    salt: o.salt,
    postOnly: o.postOnly,
  };
}

/** "26,50" SIM/kg -> wei per gram, on the 0.01 SIM/kg tick. */
export function parsePricePerKg(text: string): bigint {
  const price = simPerKgToWeiPerGram(text);
  if (price <= 0n) throw new Error("Fiyat sıfırdan büyük olmalı");
  if (price % PRICE_TICK !== 0n) throw new Error("Fiyat 0,01 SIM/kg adımının katı olmalı");
  return price;
}

function ceilDiv(a: bigint, b: bigint): bigint {
  return (a + b - 1n) / b;
}

/** SIM a buy of this notional may need: the value plus the taker fee, rounded up. */
export function buyCost(notional: bigint, feeBps: bigint = FEE_BPS): bigint {
  return ceilDiv(notional * (BPS + feeBps), BPS);
}

type OpenOrder = Pick<S["SpotOrderOut"], "side" | "lot_id" | "remaining" | "price_per_gram">;
type Fill = Pick<
  S["SpotFillOut"],
  "committed" | "buyer" | "seller" | "lot_id" | "amount" | "price_per_gram" | "maker_side" | "fee_preview"
>;

/** SIM the trader needs approved and held to place a buy of `amount` at `pricePerGram`. */
export function buyNeed(
  trader: string,
  openOrders: OpenOrder[],
  fills: Fill[],
  amount: bigint,
  pricePerGram: bigint,
  feeBps: bigint = FEE_BPS,
): bigint {
  const me = trader.toLowerCase();
  let notional = amount * pricePerGram;
  for (const o of openOrders) {
    if (o.side === BUY) notional += BigInt(o.remaining) * BigInt(o.price_per_gram);
  }
  let need = buyCost(notional, feeBps);
  for (const f of fills) {
    // `committed`: the API's rule (checks.committed_fill): not settled, or settled in a block the
    // indexer has not projected yet, while the balances still hold it (M7 review P2).
    if (!f.committed || f.buyer.toLowerCase() !== me) continue;
    need +=
      BigInt(f.amount) * BigInt(f.price_per_gram) + (f.maker_side === SELL ? BigInt(f.fee_preview) : 0n);
  }
  return need;
}

/** Lot grams the trader needs to hold to place a sell of `amount` on `lotId`. */
export function sellNeed(
  trader: string,
  lotId: bigint,
  openOrders: OpenOrder[],
  fills: Fill[],
  amount: bigint,
): bigint {
  const me = trader.toLowerCase();
  let need = amount;
  for (const o of openOrders) {
    if (o.side === SELL && BigInt(o.lot_id) === lotId) need += BigInt(o.remaining);
  }
  for (const f of fills) {
    if (f.committed && f.seller.toLowerCase() === me && BigInt(f.lot_id) === lotId) need += BigInt(f.amount);
  }
  return need;
}
