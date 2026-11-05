/** Trade and claim actions shared by several pages. */
import { useState } from "react";
import { type Address, getAddress, isAddress } from "viem";
import { useConnection, useReadContract } from "wagmi";

import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { explainError } from "../lib/errors";
import {
  GRAMS_PER_KG,
  formatKg,
  formatSim,
  parseKgToGrams,
  parseSim,
  simPerKgToWeiPerGram,
} from "../lib/units";
import { txStep } from "../lib/useTx";
import { TxButton } from "./TxButton";
import { Field } from "./ui";

const ASSET_TYPE = { Tree: 0, Harvest: 1 } as const;

function tryParse<T>(fn: () => T): [T | undefined, string | undefined] {
  try {
    return [fn(), undefined];
  } catch (e) {
    return [undefined, e instanceof Error ? e.message : String(e)];
  }
}

const ZERO: Address = "0x0000000000000000000000000000000000000000";

function useOperatorApproved(token: "trees" | "harvest", owner: Address | undefined) {
  const { trees, harvest, market } = useContracts();
  const args = [owner ?? ZERO, market.address] as const;
  // Two typed reads (the ABIs differ); only the relevant one is enabled.
  const tree = useReadContract({
    ...trees,
    functionName: "isApprovedForAll",
    args,
    query: { enabled: Boolean(owner) && token === "trees" },
  });
  const lot = useReadContract({
    ...harvest,
    functionName: "isApprovedForAll",
    args,
    query: { enabled: Boolean(owner) && token === "harvest" },
  });
  return (token === "trees" ? tree.data : lot.data) === true;
}

function approvalStep(isTree: boolean, contracts: ReturnType<typeof useContracts>, approved: boolean) {
  const args = [contracts.market.address, true] as const;
  return isTree
    ? txStep("Pazaryerine onay", { ...contracts.trees, functionName: "setApprovalForAll", args }, approved)
    : txStep("Pazaryerine onay", { ...contracts.harvest, functionName: "setApprovalForAll", args }, approved);
}

/** setApprovalForAll (once) + list. Tree: fixed amount 1, price in SIM. Lot: kg + SIM/kg. */
export function ListForSale({
  assetType,
  tokenId,
  maxGrams,
}: {
  assetType: "Tree" | "Harvest";
  tokenId: number;
  maxGrams?: number;
}) {
  const { address } = useConnection();
  const contracts = useContracts();
  const isTree = assetType === "Tree";
  const approved = useOperatorApproved(isTree ? "trees" : "harvest", address);
  const [kg, setKg] = useState(maxGrams ? String(maxGrams / 1000).replace(".", ",") : "");
  const [price, setPrice] = useState("");

  const [grams, kgError] = isTree ? [1n, undefined] : tryParse(() => parseKgToGrams(kg));
  const [unitPrice, priceError] = tryParse(() => (isTree ? parseSim(price) : simPerKgToWeiPerGram(price)));
  const tooMuch = !isTree && grams !== undefined && maxGrams !== undefined && grams > BigInt(maxGrams);
  const invalid = !grams || grams <= 0n || !unitPrice || unitPrice <= 0n || tooMuch;

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {!isTree && (
          <Field
            label="Miktar (kg)"
            hint={maxGrams !== undefined ? `En fazla ${formatKg(maxGrams)}` : undefined}
          >
            <input className="input" value={kg} onChange={(e) => setKg(e.target.value)} placeholder="30" />
          </Field>
        )}
        <Field label={isTree ? "Fiyat (SIM)" : "Fiyat (SIM/kg)"}>
          <input
            className="input"
            value={price}
            onChange={(e) => setPrice(e.target.value)}
            placeholder={isTree ? "1200" : "25"}
          />
        </Field>
      </div>
      {price && priceError && <p className="text-xs text-red-600">{priceError}</p>}
      {kg && kgError && <p className="text-xs text-red-600">{kgError}</p>}
      {tooMuch && <p className="text-xs text-red-600">Elinizdeki miktardan fazla</p>}
      <TxButton
        disabled={invalid}
        steps={() =>
          grams && unitPrice
            ? [
                approvalStep(isTree, contracts, approved),
                txStep("İlan ver", {
                  ...contracts.market,
                  functionName: "list",
                  args: [ASSET_TYPE[assetType], BigInt(tokenId), grams, unitPrice],
                }),
              ]
            : null
        }
      >
        Satışa çıkar
      </TxButton>
    </div>
  );
}

/** SIM approve (if allowance is short) + buy. maxPricePerUnit = the price the buyer saw. */
export function BuyListing({ listing }: { listing: S["ListingOut"] }) {
  const { address } = useConnection();
  const contracts = useContracts();
  const isTree = listing.asset_type === "Tree";
  const [kg, setKg] = useState(isTree ? "" : String(listing.fillable_amount / 1000).replace(".", ","));
  const { data: allowance } = useReadContract({
    ...contracts.sim,
    functionName: "allowance",
    args: [address ?? ZERO, contracts.market.address],
    query: { enabled: Boolean(address) },
  });

  const [amount, amountError] = isTree ? [1n, undefined] : tryParse(() => parseKgToGrams(kg));
  const price = BigInt(listing.price_per_unit);
  const total = amount ? amount * price : 0n;
  const own = address?.toLowerCase() === listing.seller;
  const tooMuch = amount !== undefined && amount > BigInt(listing.fillable_amount);
  const invalid = own || !amount || amount <= 0n || tooMuch || listing.fillable_amount === 0;

  return (
    <div className="space-y-2">
      {!isTree && (
        <div className="flex items-center gap-2">
          <input
            className="input w-28"
            value={kg}
            onChange={(e) => setKg(e.target.value)}
            aria-label="Miktar (kg)"
          />
          <span className="text-sm text-stone-500">kg</span>
        </div>
      )}
      {kg && amountError && <p className="text-xs text-red-600">{amountError}</p>}
      {!own && amount !== undefined && amount > 0n && (
        <p className="text-xs text-stone-500">Toplam: {formatSim(total)}</p>
      )}
      <TxButton
        disabled={invalid}
        steps={() =>
          amount
            ? [
                txStep(
                  "SIM harcama onayı",
                  { ...contracts.sim, functionName: "approve", args: [contracts.market.address, total] },
                  (allowance ?? 0n) >= total,
                ),
                txStep("Satın al", {
                  ...contracts.market,
                  functionName: "buy",
                  args: [BigInt(listing.listing_id), amount, price],
                }),
              ]
            : null
        }
      >
        {own ? "Sizin ilanınız" : "Satın al"}
      </TxButton>
    </div>
  );
}

/** Pull-based claim: tokens are minted to a recipient the claimant chooses. */
export function ClaimButton({ lotId, grams }: { lotId: number; grams: number }) {
  const { address } = useConnection();
  const contracts = useContracts();
  const [recipient, setRecipient] = useState("");
  const target = recipient.trim() || address;
  const valid = target !== undefined && isAddress(target);
  return (
    <div className="space-y-2">
      <input
        className="input"
        value={recipient}
        onChange={(e) => setRecipient(e.target.value)}
        placeholder={address ? `Alıcı adres (boş: ${address.slice(0, 8)}…)` : "Alıcı adres"}
        aria-label="Alıcı adres"
      />
      {recipient && !valid && <p className="text-xs text-red-600">Geçersiz adres</p>}
      <TxButton
        disabled={!valid}
        steps={() =>
          valid
            ? [
                txStep("Claim", {
                  ...contracts.seasons,
                  functionName: "claim",
                  args: [BigInt(lotId), getAddress(target)],
                }),
              ]
            : null
        }
      >
        {formatKg(grams)} talep et
      </TxButton>
    </div>
  );
}

const HAL_SLIPPAGE_BPS = 100n; // accept up to 1% below the quote (the quota may fill meanwhile)

/** Sell to the NPC Hal: live quote, then (approval once) + sellToHal. The produce is consumed. */
export function SellToHal({ lotId, maxGrams }: { lotId: number; maxGrams: number }) {
  const { address } = useConnection();
  const contracts = useContracts();
  const [kg, setKg] = useState(String(maxGrams / 1000).replace(".", ","));
  const [grams, kgError] = tryParse(() => parseKgToGrams(kg));
  const valid = grams !== undefined && grams > 0n && grams <= BigInt(maxGrams);

  const quote = useReadContract({
    ...contracts.hal,
    functionName: "quote",
    args: [BigInt(lotId), grams ?? 0n],
    query: { enabled: valid, refetchInterval: 5_000 },
  });
  const approval = useReadContract({
    ...contracts.harvest,
    functionName: "isApprovedForAll",
    args: [address ?? ZERO, contracts.hal.address],
    query: { enabled: Boolean(address) },
  });
  const total = quote.data;
  const quoteError = quote.error ? explainError(quote.error).message : undefined;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <input
          className="input w-28"
          value={kg}
          onChange={(e) => setKg(e.target.value)}
          aria-label="Hal'e satılacak kg"
        />
        <span className="text-sm text-stone-500">kg</span>
      </div>
      {kg && kgError && <p className="text-xs text-red-600">{kgError}</p>}
      {grams !== undefined && grams > BigInt(maxGrams) && (
        <p className="text-xs text-red-600">Elinizdeki miktardan fazla</p>
      )}
      {valid && (
        <p className="text-xs text-stone-500">
          {total !== undefined
            ? `Hal teklifi: ${formatSim(total)} (ortalama ${formatSim((total * GRAMS_PER_KG) / grams)}/kg)`
            : (quoteError ?? "Teklif alınıyor…")}
        </p>
      )}
      <TxButton
        disabled={!valid || total === undefined}
        steps={() =>
          valid && total !== undefined
            ? [
                txStep(
                  "Hal'e onay",
                  {
                    ...contracts.harvest,
                    functionName: "setApprovalForAll",
                    args: [contracts.hal.address, true],
                  },
                  approval.data === true,
                ),
                txStep("Hal'e sat", {
                  ...contracts.hal,
                  functionName: "sellToHal",
                  args: [BigInt(lotId), grams, (total * (10_000n - HAL_SLIPPAGE_BPS)) / 10_000n / grams],
                }),
              ]
            : null
        }
      >
        Hal'e sat
      </TxButton>
    </div>
  );
}
