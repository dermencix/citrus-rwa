/**
 * Producer agreements (M11, ADR-0013): validation, wording and the service fee state of a tree.
 * Pure. `validateAgreement` is the contract's `CitrusSeasonManager._validateAgreement` rule for rule;
 * if one changes, the other and both sides' tests change too.
 */
import type { S } from "./api";
import { MAX_BATCH, chunks } from "./plan";
import { formatSim } from "./units";

export type AgreementKind = S["AgreementOut"]["kind"];

/** `AgreementKind` values in the contract (0 = None, which it rejects). */
export const AGREEMENT_KINDS: Record<AgreementKind, number> = { HarvestShare: 1, FixedFee: 2, Hybrid: 3 };
export const AGREEMENT_LABELS: Record<AgreementKind, string> = {
  HarvestShare: "Hasat paylaşımı",
  FixedFee: "Sabit hizmet bedeli",
  Hybrid: "Hibrit",
};
export const BPS = 10_000;
/** CitrusSeasonManager.MAX_FEE_WEI: `fee * MAX_BATCH` cannot overflow. */
export const MAX_FEE_WEI = 2n ** 128n - 1n;

export const chargesFee = (kind: AgreementKind): boolean => kind !== "HarvestShare";

/** The contract's rule; null when the agreement is valid, otherwise why not (Turkish). */
export function validateAgreement(a: { kind: AgreementKind; bps: number; feeWei: bigint }): string | null {
  if (!Number.isInteger(a.bps) || a.bps < 0) return "Pay 0 ile 10.000 bps arasında bir tam sayı olmalı";
  if (a.kind === "HarvestShare") {
    if (a.bps > BPS) return "Hak sahibi payı en çok 10.000 bps (%100) olabilir";
    if (a.feeWei !== 0n) return "Hasat paylaşımında hizmet bedeli olmaz";
    return null;
  }
  if (a.feeWei <= 0n) return "Hizmet bedeli sıfırdan büyük olmalı";
  if (a.feeWei > MAX_FEE_WEI) return "Hizmet bedeli çok büyük";
  if (a.kind === "FixedFee" && a.bps !== BPS)
    return "Sabit ücrette ürünün tamamı hak sahibine gider (10.000 bps)";
  if (a.kind === "Hybrid" && (a.bps === 0 || a.bps >= BPS)) {
    return "Hibritte hak sahibi payı %0 ile %100 arasında olmalı (uçlar hariç)";
  }
  return null;
}

const percent = (bps: number) => `%${(bps / 100).toLocaleString("tr-TR")}`;

/** "Hibrit · ağaç başına 50 SIM + hak sahibi %70, üretici %30". */
export function agreementText(
  a: Pick<S["AgreementOut"], "kind" | "beneficiary_share_bps" | "fixed_fee_wei">,
) {
  const split = `hak sahibi ${percent(a.beneficiary_share_bps)}, üretici ${percent(BPS - a.beneficiary_share_bps)}`;
  const fee = `ağaç başına ${formatSim(a.fixed_fee_wei)}`;
  switch (a.kind) {
    case "HarvestShare":
      return `Hasat paylaşımı · ${split}`;
    case "FixedFee":
      return `Sabit hizmet bedeli · ${fee}; ürünün tamamı hak sahibine`;
    case "Hybrid":
      return `Hibrit · ${fee} + ${split}`;
  }
}

export type FeeTree = Pick<
  S["TreeSeasonOut"],
  "tree_id" | "beneficiary" | "fee_wei" | "fee_due_wei" | "fee_paid" | "fee_payer" | "forfeited_grams"
>;
export type FeeStatus = "none" | "paid" | "due" | "overdue" | "forfeited";

/** Payable while Locked until the plan deadline (inclusive), like `payServiceFees`. */
export const feePayable = (season: Pick<S["SeasonOut"], "state" | "plan_deadline_day">, today: number) =>
  season.state === "Locked" && today <= season.plan_deadline_day;

/**
 * - none: no fee (harvest share, or the producer's own tree);
 * - paid; forfeited: the share went to the producer on approval;
 * - due: can still be paid (or the season has not reached Locked yet);
 * - overdue: can no longer be paid; the share goes to the producer when the report is approved.
 */
export function feeStatus(
  tree: Pick<FeeTree, "fee_wei" | "fee_paid" | "forfeited_grams">,
  season: Pick<S["SeasonOut"], "state" | "plan_deadline_day">,
  today: number,
): FeeStatus {
  if (tree.forfeited_grams != null) return "forfeited";
  if (BigInt(tree.fee_wei) === 0n) return "none";
  if (tree.fee_paid) return "paid";
  const before = season.state === "Open" || season.state === "Snapshotting";
  return before || feePayable(season, today) ? "due" : "overdue";
}

export const FEE_STATUS_TEXT: Record<FeeStatus, string> = {
  none: "—",
  paid: "Ödendi",
  due: "Bekliyor",
  overdue: "Ödenmedi",
  forfeited: "El kondu",
};

/** Unpaid trees (ascending ids, one `payServiceFees` per MAX_BATCH), what they owe and what was paid. */
export function feeTotals(
  trees: readonly Pick<FeeTree, "tree_id" | "fee_wei" | "fee_due_wei" | "fee_paid">[],
) {
  const unpaid = trees
    .filter((t) => BigInt(t.fee_due_wei) > 0n)
    .map((t) => t.tree_id)
    .sort((a, b) => a - b);
  const due = trees.reduce((sum, t) => sum + BigInt(t.fee_due_wei), 0n);
  const paid = trees.reduce((sum, t) => sum + (t.fee_paid ? BigInt(t.fee_wei) : 0n), 0n);
  return { unpaid, due, paid, batches: chunks(unpaid, MAX_BATCH) };
}
