import { describe, expect, it } from "vitest";

import { MAX_FEE_WEI, agreementText, feeStatus, feeTotals, validateAgreement } from "./agreement";

const FEE = 50n * 10n ** 18n;

describe("validateAgreement (CitrusSeasonManager._validateAgreement)", () => {
  const ok = (kind: Parameters<typeof validateAgreement>[0]["kind"], bps: number, feeWei: bigint) =>
    validateAgreement({ kind, bps, feeWei }) === null;

  it("harvest share: any share up to 100%, no fee", () => {
    expect(ok("HarvestShare", 0, 0n)).toBe(true);
    expect(ok("HarvestShare", 10_000, 0n)).toBe(true);
    expect(ok("HarvestShare", 10_001, 0n)).toBe(false);
    expect(ok("HarvestShare", 7_000, 1n)).toBe(false);
  });

  it("fixed fee: exactly 100% to the beneficiary, 0 < fee <= MAX", () => {
    expect(ok("FixedFee", 10_000, 1n)).toBe(true);
    expect(ok("FixedFee", 10_000, MAX_FEE_WEI)).toBe(true);
    expect(ok("FixedFee", 10_000, MAX_FEE_WEI + 1n)).toBe(false);
    expect(ok("FixedFee", 10_000, 0n)).toBe(false);
    expect(ok("FixedFee", 9_999, FEE)).toBe(false);
  });

  it("hybrid: strictly between 0% and 100%, 0 < fee <= MAX", () => {
    expect(ok("Hybrid", 1, FEE)).toBe(true);
    expect(ok("Hybrid", 9_999, MAX_FEE_WEI)).toBe(true);
    expect(ok("Hybrid", 0, FEE)).toBe(false);
    expect(ok("Hybrid", 10_000, FEE)).toBe(false);
    expect(ok("Hybrid", 7_000, 0n)).toBe(false);
    expect(ok("Hybrid", 7_000, MAX_FEE_WEI + 1n)).toBe(false);
  });

  it("says why in Turkish", () => {
    expect(validateAgreement({ kind: "Hybrid", bps: 10_000, feeWei: FEE })).toMatch(/uçlar hariç/);
    expect(validateAgreement({ kind: "HarvestShare", bps: 7_000, feeWei: 1n })).toMatch(
      /hizmet bedeli olmaz/,
    );
  });
});

describe("agreementText", () => {
  it("names each kind with its terms", () => {
    const fee = FEE.toString();
    expect(agreementText({ kind: "HarvestShare", beneficiary_share_bps: 7_000, fixed_fee_wei: "0" })).toBe(
      "Hasat paylaşımı · hak sahibi %70, üretici %30",
    );
    expect(agreementText({ kind: "FixedFee", beneficiary_share_bps: 10_000, fixed_fee_wei: fee })).toBe(
      "Sabit hizmet bedeli · ağaç başına 50 SIM; ürünün tamamı hak sahibine",
    );
    expect(agreementText({ kind: "Hybrid", beneficiary_share_bps: 7_050, fixed_fee_wei: fee })).toBe(
      "Hibrit · ağaç başına 50 SIM + hak sahibi %70,5, üretici %29,5",
    );
  });
});

describe("feeStatus", () => {
  const tree = (over: Partial<{ fee_wei: string; fee_paid: boolean; forfeited_grams: number | null }>) => ({
    fee_wei: FEE.toString(),
    fee_paid: false,
    forfeited_grams: null,
    ...over,
  });
  const locked = { state: "Locked", plan_deadline_day: 80 };

  it("follows the payment window", () => {
    expect(feeStatus(tree({ fee_wei: "0" }), locked, 50)).toBe("none");
    expect(feeStatus(tree({ fee_paid: true }), locked, 90)).toBe("paid");
    expect(feeStatus(tree({}), locked, 80)).toBe("due"); // the deadline day itself
    expect(feeStatus(tree({}), locked, 81)).toBe("overdue");
    expect(feeStatus(tree({}), { state: "Harvesting", plan_deadline_day: 80 }, 70)).toBe("overdue");
    expect(feeStatus(tree({}), { state: "Open", plan_deadline_day: 80 }, 70)).toBe("due");
    expect(feeStatus(tree({ forfeited_grams: 0 }), { state: "Finalized", plan_deadline_day: 80 }, 99)).toBe(
      "forfeited",
    );
  });
});

describe("feeTotals", () => {
  it("sums what is due and paid, unpaid trees ascending in batches of 50", () => {
    const trees = Array.from({ length: 52 }, (_, i) => ({
      tree_id: 52 - i,
      fee_wei: FEE.toString(),
      fee_due_wei: i === 0 ? "0" : FEE.toString(),
      fee_paid: i === 0,
    }));
    const totals = feeTotals(trees);
    expect(totals.unpaid[0]).toBe(1);
    expect(totals.unpaid).toHaveLength(51);
    expect(totals.due).toBe(51n * FEE);
    expect(totals.paid).toBe(FEE);
    expect(totals.batches.map((b) => b.length)).toEqual([50, 1]);
  });
});
