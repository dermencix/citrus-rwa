/** Trade and claim actions shared by several pages. */
import { useState } from "react";
import { type Address, getAddress, isAddress } from "viem";
import { useConnection, useReadContract } from "wagmi";

import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { explainError } from "../lib/errors";
import { chunks } from "../lib/plan";
import { useLot } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import {
  GRAMS_PER_KG,
  formatKg,
  formatSim,
  parseKgToGrams,
  parseSim,
  simPerKgToWeiPerGram,
} from "../lib/units";
import { txStep } from "../lib/useTx";
import { allowanceAtLeast, approvedForAll, nothingToClaim } from "../lib/txChecks";
import { TxButton } from "./TxButton";
import { Field } from "./ui";

const ASSET_TYPE = { Tree: 0, Harvest: 1 } as const;
const NO_EXPIRY = 2 ** 32 - 1; // CitrusMarketplace.NO_EXPIRY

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
    ? txStep(
        "Pazaryerine onay",
        { ...contracts.trees, functionName: "setApprovalForAll", args },
        { skip: approved, alreadyDone: approvedForAll(contracts.trees, contracts.market.address) },
      )
    : txStep(
        "Pazaryerine onay",
        { ...contracts.harvest, functionName: "setApprovalForAll", args },
        { skip: approved, alreadyDone: approvedForAll(contracts.harvest, contracts.market.address) },
      );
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
  // ADR-0010: a listing has a last day. Lots default to the lot's own last day; trees to none.
  const lot = useLot(tokenId, !isTree);
  const lotLastDay = isTree ? undefined : lot.data?.expiry_day;
  const [lastDay, setLastDay] = useState("");
  const { today, formatDay } = useSimCalendar();
  const chosenDay = lastDay.trim() === "" ? (lotLastDay ?? NO_EXPIRY) : Number(lastDay);
  const dayError =
    !Number.isInteger(chosenDay) || chosenDay < today
      ? "Son gün bugünden önce olamaz"
      : lotLastDay !== undefined && chosenDay > lotLastDay
        ? "Son gün partinin son kullanma gününü geçemez"
        : undefined;

  const [grams, kgError] = isTree ? [1n, undefined] : tryParse(() => parseKgToGrams(kg));
  const [unitPrice, priceError] = tryParse(() => (isTree ? parseSim(price) : simPerKgToWeiPerGram(price)));
  const tooMuch = !isTree && grams !== undefined && maxGrams !== undefined && grams > BigInt(maxGrams);
  const invalid = !grams || grams <= 0n || !unitPrice || unitPrice <= 0n || tooMuch || Boolean(dayError);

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
        <Field
          label="Son gün (isteğe bağlı)"
          hint={
            chosenDay === NO_EXPIRY
              ? "Süresiz: iptal edene, ağaç el değiştirene veya toplu iptale kadar"
              : `${formatDay(chosenDay)} sonuna kadar alınabilir`
          }
        >
          <input
            className="input"
            type="number"
            value={lastDay}
            onChange={(e) => setLastDay(e.target.value)}
            placeholder={lotLastDay !== undefined ? String(lotLastDay) : "Süresiz"}
            aria-label="İlanın son günü"
          />
        </Field>
      </div>
      {dayError && <p className="text-xs text-red-600">{dayError}</p>}
      {price && priceError && <p className="text-xs text-red-600">{priceError}</p>}
      {kg && kgError && <p className="text-xs text-red-600">{kgError}</p>}
      {tooMuch && <p className="text-xs text-red-600">Elinizdeki miktardan fazla</p>}
      <TxButton
        disabled={invalid}
        flowId={`list:${assetType}:${tokenId}`}
        steps={() =>
          grams && unitPrice
            ? [
                approvalStep(isTree, contracts, approved),
                txStep("İlan ver", {
                  ...contracts.market,
                  functionName: "list",
                  args: [ASSET_TYPE[assetType], BigInt(tokenId), grams, unitPrice, chosenDay],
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

/** ADR-0010: ends every listing the user has made so far; optionally revokes the marketplace's
 * approval first. Revoking alone would leave the listings to come back once approval is granted again. */
export function SellerControls() {
  const { address } = useConnection();
  const contracts = useContracts();
  const treesApproved = useOperatorApproved("trees", address);
  const harvestApproved = useOperatorApproved("harvest", address);
  const epoch = txStep("Bütün ilanları iptal", {
    ...contracts.market,
    functionName: "incrementEpoch",
    args: [],
  });
  return (
    <div className="flex flex-wrap gap-2">
      <TxButton variant="secondary" steps={() => [epoch]}>
        Bütün açık ilanlarımı iptal et
      </TxButton>
      <TxButton
        variant="secondary"
        steps={() => [
          txStep(
            "Ağaç onayını kaldır",
            {
              ...contracts.trees,
              functionName: "setApprovalForAll",
              args: [contracts.market.address, false],
            },
            !treesApproved,
          ),
          txStep(
            "Parti onayını kaldır",
            {
              ...contracts.harvest,
              functionName: "setApprovalForAll",
              args: [contracts.market.address, false],
            },
            !harvestApproved,
          ),
          epoch,
        ]}
      >
        Pazar onayını kaldır ve ilanlarımı iptal et
      </TxButton>
    </div>
  );
}

/** §4.4: which season rights come with a tree bought now. */
export function SeasonRights({ rights }: { rights: S["ListingRightsOut"] }) {
  return (
    <div className="space-y-1 text-xs">
      {rights.frozen && <p className="text-amber-700">Snapshot sürüyor: ağaç şu an satın alınamaz.</p>}
      {rights.included.map((label) => (
        <p key={label} className="text-leaf-700">
          {label} sezonunun ürün hakkı ağaçla birlikte size geçer (snapshot henüz alınmadı).
        </p>
      ))}
      {rights.kept_by_seller.map((label) => (
        <p key={label} className="text-amber-700">
          {label} sezonunun ürün hakkı satıcıda kalır (snapshot alındı).
        </p>
      ))}
      {rights.included.length === 0 && rights.kept_by_seller.length === 0 && !rights.frozen && (
        <p className="text-stone-500">Açık sezon yok: sonraki sezonların hakkı ağaçla birlikte size geçer.</p>
      )}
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
      {isTree && listing.rights && <SeasonRights rights={listing.rights} />}
      <TxButton
        disabled={invalid}
        flowId={`buy:${listing.listing_id}`}
        steps={() =>
          amount
            ? [
                txStep(
                  "SIM harcama onayı",
                  { ...contracts.sim, functionName: "approve", args: [contracts.market.address, total] },
                  {
                    skip: (allowance ?? 0n) >= total,
                    alreadyDone: allowanceAtLeast(contracts.sim, contracts.market.address, total),
                  },
                ),
                txStep("Satın al", {
                  ...contracts.market,
                  functionName: "buy",
                  // Trees: the snapshot count shown above; if a snapshot starts first, the purchase
                  // reverts instead of silently leaving that season's right with the seller.
                  args: [BigInt(listing.listing_id), amount, price, listing.rights?.snapshot_count ?? 0],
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
/** ADR-0011: claims every given lot to the user's own address, one all-or-nothing transaction per
 * MAX_BATCH lots. The caller passes only lots that can still be claimed (active, share > 0). */
export function ClaimAll({ lots }: { lots: { lot_id: number; claimable: number }[] }) {
  const { address } = useConnection();
  const contracts = useContracts();
  const sorted = [...lots].sort((a, b) => a.lot_id - b.lot_id);
  const grams = sorted.reduce((sum, l) => sum + l.claimable, 0);
  return (
    <TxButton
      disabled={!address || sorted.length === 0}
      flowId="claim-all"
      steps={() =>
        address
          ? chunks(sorted).map((part, i, all) => {
              const lotIds = part.map((l) => BigInt(l.lot_id));
              return txStep(
                all.length > 1 ? `Claim (${i + 1}/${all.length})` : "Claim",
                { ...contracts.seasons, functionName: "claimBatch", args: [lotIds, getAddress(address)] },
                { alreadyDone: nothingToClaim(contracts.seasons, lotIds) },
              );
            })
          : null
      }
    >
      Hepsini al ({sorted.length} parti, {formatKg(grams)})
    </TxButton>
  );
}

export function ClaimButton({
  lotId,
  grams,
  blockedReason,
}: {
  lotId: number;
  grams: number;
  /** Why this share cannot be claimed now (see lib/claims.ts); the button stays disabled. */
  blockedReason?: string;
}) {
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
      {blockedReason && <p className="text-xs text-amber-700">{blockedReason}</p>}
      <TxButton
        disabled={!valid || blockedReason !== undefined}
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
        flowId={`hal:${lotId}`}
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
                  {
                    skip: approval.data === true,
                    alreadyDone: approvedForAll(contracts.harvest, contracts.hal.address),
                  },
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
