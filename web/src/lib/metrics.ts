/**
 * Market quality measures (M7.6.3): formatting for the exchange page.
 *
 * These are statistics computed by the API (shares, bps, averaged kg, seconds), not amounts: they
 * arrive as floats and are only shown, never used in a transaction. Amounts stay in `units.ts`.
 */
import type { S } from "./api";

export type Metrics = S["ExchangeMetricsOut"];
export type ProductQuality = S["ProductQualityOut"];

const number = (digits: number) =>
  new Intl.NumberFormat("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const MISSING = "—";

/** 0..1 → "%30". */
export function formatShare(share: number | null | undefined): string {
  if (share === null || share === undefined) return MISSING;
  return `%${number(0).format(share * 100)}`;
}

/** Basis points → a percentage with two decimals: 80 → "%0,80". */
export function formatBps(bps: number | null | undefined): string {
  if (bps === null || bps === undefined) return MISSING;
  const sign = bps < 0 ? "-" : "";
  return `${sign}%${number(2).format(Math.abs(bps) / 100)}`;
}

export function formatKgFloat(kg: number | null | undefined): string {
  if (kg === null || kg === undefined) return MISSING;
  return `${number(1).format(kg)} kg`;
}

const UNITS: Record<Metrics["unit"], string> = { second: "sn", event: "olay", round: "tur" };

/** A duration in the tape's unit: seconds on the live stack, events without a clock. */
export function formatDuration(value: number | null | undefined, unit: Metrics["unit"]): string {
  if (value === null || value === undefined) return MISSING;
  return `${number(unit === "second" ? 1 : 0).format(value)} ${UNITS[unit]}`;
}

/** The measures of a product; undefined when the window saw nothing of it. */
export function productQuality(
  m: Metrics | undefined,
  cropId: number,
  grade: number,
): ProductQuality | undefined {
  return m?.products.find((p) => p.crop_id === cropId && p.grade === grade);
}

/** Enough to say something: the book was observed and was two-sided some of the time. */
export function hasBook(q: ProductQuality | undefined): q is ProductQuality {
  return q !== undefined && q.observed > 0 && q.two_sided_share !== null;
}

export type LotQuality = S["LotQualityOut"];

/** The measures of one lot's book; undefined when the window saw nothing of it. */
export function lotQuality(m: Metrics | undefined, lotId: number): LotQuality | undefined {
  return m?.lots.find((l) => l.lot_id === lotId);
}

/** The market maker's obligation as RTS 8 words it (M7.6.3): two-sided within the spread limit,
 *  at least this much on each side, this share of the time. Only measured (§19). */
export const OBLIGATION = { minKg: 10, share: 0.5 } as const;
