// The shared EIP-712 spot order vector (contracts/test/vectors/spot_order.json), also checked in
// Solidity and Python. M7.5 signs orders the same way through the wallet's eth_signTypedData_v4.
import { getAddress, hashDomain, hashStruct, hashTypedData, keccak256, toHex } from "viem";
import { mnemonicToAccount } from "viem/accounts";
import { describe, expect, it } from "vitest";

import {
  BUY,
  ORDER_TYPES,
  SELL,
  type SpotOrder,
  buyCost,
  buyNeed,
  fromApiOrder,
  newSalt,
  orderDomain,
  parsePricePerKg,
  sellNeed,
  toApiOrder,
} from "./spotOrder";

import raw from "../../../contracts/test/vectors/spot_order.json?raw";

interface Vector {
  mnemonic: string;
  traderIndex: number;
  domain: { name: string; version: string; chainId: string; verifyingContract: `0x${string}` };
  order: Record<string, string | boolean>;
  typeHash: string;
  domainSeparator: string;
  structHash: string;
  digest: string;
  signature: string;
}

const vector = JSON.parse(raw) as Vector;

const types = {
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

const o = vector.order;
const message = {
  trader: getAddress(String(o.trader)),
  side: Number(o.side),
  lotId: BigInt(String(o.lotId)),
  amount: BigInt(String(o.amount)),
  pricePerGram: BigInt(String(o.pricePerGram)),
  validUntilDay: Number(o.validUntilDay),
  epoch: BigInt(String(o.epoch)),
  salt: BigInt(String(o.salt)),
  postOnly: o.postOnly === true,
};
const domain = {
  name: vector.domain.name,
  version: vector.domain.version,
  chainId: Number(vector.domain.chainId),
  verifyingContract: getAddress(vector.domain.verifyingContract),
};

describe("spot order EIP-712 vector", () => {
  it("has the contract's type hash", () => {
    const typeString =
      "Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram," +
      "uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)";
    expect(keccak256(toHex(typeString))).toBe(vector.typeHash);
  });

  it("hashes the domain, the order and the digest like the contract", () => {
    const domainTypes = {
      EIP712Domain: [
        { name: "name", type: "string" },
        { name: "version", type: "string" },
        { name: "chainId", type: "uint256" },
        { name: "verifyingContract", type: "address" },
      ],
    } as const;
    expect(hashDomain({ domain: { ...domain, chainId: BigInt(domain.chainId) }, types: domainTypes })).toBe(
      vector.domainSeparator,
    );
    expect(hashStruct({ data: message, primaryType: "Order", types })).toBe(vector.structHash);
    expect(hashTypedData({ domain, types, primaryType: "Order", message })).toBe(vector.digest);
  });

  it("signs to the same bytes from the public test mnemonic", async () => {
    const account = mnemonicToAccount(vector.mnemonic, { addressIndex: vector.traderIndex });
    expect(account.address).toBe(message.trader);
    const signature = await account.signTypedData({ domain, types, primaryType: "Order", message });
    expect(signature).toBe(vector.signature);
  });
});

describe("spotOrder helpers", () => {
  const trader = getAddress(String(vector.order.trader));
  const order: SpotOrder = {
    trader,
    side: SELL,
    lotId: 1n,
    amount: 146_000n,
    pricePerGram: 27_350_000_000_000_000n,
    validUntilDay: 500,
    epoch: 0n,
    salt: BigInt(String(vector.order.salt)),
    postOnly: true,
  };

  it("signs the vector through the app's own domain and types", async () => {
    const account = mnemonicToAccount(vector.mnemonic, { addressIndex: vector.traderIndex });
    const domain = orderDomain(Number(vector.domain.chainId), getAddress(vector.domain.verifyingContract));
    expect(hashTypedData({ domain, types: ORDER_TYPES, primaryType: "Order", message: order })).toBe(
      vector.digest,
    );
    const signature = await account.signTypedData({
      domain,
      types: ORDER_TYPES,
      primaryType: "Order",
      message: order,
    });
    expect(signature).toBe(vector.signature);
  });

  it("writes the API body and reads a listed order back", () => {
    const body = toApiOrder(order);
    expect(body).toEqual({
      trader: trader.toLowerCase(),
      side: 1,
      lotId: "1",
      amount: "146000",
      pricePerGram: "27350000000000000",
      validUntilDay: 500,
      epoch: "0",
      salt: String(vector.order.salt),
      postOnly: true,
    });
    const listed = {
      trader: body.trader,
      side: 1,
      lot_id: 1,
      amount: 146_000,
      price_per_gram: body.pricePerGram,
      valid_until_day: 500,
      epoch: "0",
      salt: body.salt,
      post_only: true,
    } as unknown as Parameters<typeof fromApiOrder>[0];
    expect(fromApiOrder(listed)).toEqual({ ...order, trader: body.trader });
  });

  it("parses prices on the 0.01 SIM/kg tick", () => {
    expect(parsePricePerKg("26,50")).toBe(26_500_000_000_000_000n);
    expect(parsePricePerKg("26.5")).toBe(26_500_000_000_000_000n);
    expect(() => parsePricePerKg("26,505")).toThrow("adım");
    expect(() => parsePricePerKg("0")).toThrow();
  });

  it("makes a 256-bit salt from random bytes", () => {
    expect(newSalt((b) => b.fill(255))).toBe(2n ** 256n - 1n);
    expect(newSalt((b) => b.fill(0))).toBe(0n);
  });

  // Same numbers as backend tests/api/test_exchange_api.py::test_buys_reserve_the_taker_fee:
  // 1,000 SIM covers a 39.6 kg buy at 25 SIM/kg with the 1% fee, not 39.604 kg.
  it("buy need matches the API's commitment rule", () => {
    const p25 = 25n * 10n ** 15n;
    const sim = 10n ** 18n;
    expect(buyNeed(trader, [], [], 39_600n, p25, 100n)).toBeLessThanOrEqual(1_000n * sim);
    expect(buyNeed(trader, [], [], 39_604n, p25, 100n)).toBeGreaterThan(1_000n * sim);
    expect(buyCost(1n, 100n)).toBe(2n); // rounded up
    // The fee in force, not a fixed 1%: at 2% the same 4 kg at 25 SIM/kg reserves 102 SIM.
    expect(buyNeed(trader, [], [], 4_000n, p25, 200n)).toBe(102n * sim);
    const open = [{ side: BUY, lot_id: 2, remaining: 1_000, price_per_gram: p25.toString() }];
    const fills = [
      {
        committed: true, // sending
        buyer: trader,
        seller: "0xb",
        lot_id: 1,
        amount: 1_000,
        price_per_gram: p25.toString(),
        maker_side: SELL,
        fee_preview: (p25 * 10n).toString(),
      },
      {
        committed: false, // settled and projected: the balance already paid it
        buyer: trader,
        seller: "0xb",
        lot_id: 1,
        amount: 9_999,
        price_per_gram: p25.toString(),
        maker_side: SELL,
        fee_preview: "0",
      },
    ] as Parameters<typeof buyNeed>[2];
    expect(buyNeed(trader, open as Parameters<typeof buyNeed>[1], fills, 1_000n, p25, 100n)).toBe(
      buyCost(2_000n * p25, 100n) + 1_000n * p25 + p25 * 10n,
    );
  });

  it("sell need counts open sells and unsettled fills on the same lot", () => {
    const open = [
      { side: SELL, lot_id: 1, remaining: 4_000, price_per_gram: "1" },
      { side: SELL, lot_id: 2, remaining: 9_000, price_per_gram: "1" },
      { side: BUY, lot_id: 1, remaining: 9_000, price_per_gram: "1" },
    ] as Parameters<typeof sellNeed>[2];
    const fills = [
      {
        committed: true, // matched
        buyer: "0xb",
        seller: trader,
        lot_id: 1,
        amount: 3_000,
        price_per_gram: "1",
        maker_side: SELL,
        fee_preview: "0",
      },
      {
        // Settled on chain, but the indexer has not projected its block: the balance still holds it.
        committed: true,
        buyer: "0xb",
        seller: trader,
        lot_id: 1,
        amount: 500,
        price_per_gram: "1",
        maker_side: SELL,
        fee_preview: "0",
      },
    ] as Parameters<typeof sellNeed>[3];
    expect(sellNeed(trader, 1n, open, fills, 3_000n)).toBe(10_500n);
  });
});
