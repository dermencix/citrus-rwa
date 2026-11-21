// The shared EIP-712 spot order vector (contracts/test/vectors/spot_order.json), also checked in
// Solidity and Python. M7.5 signs orders the same way through the wallet's eth_signTypedData_v4.
import { getAddress, hashDomain, hashStruct, hashTypedData, keccak256, toHex } from "viem";
import { mnemonicToAccount } from "viem/accounts";
import { describe, expect, it } from "vitest";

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
