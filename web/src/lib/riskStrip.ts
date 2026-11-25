/**
 * The terminal's harvest risk strip (M8.6, ADR-0012): the weekly climatology (M6.2) over the weeks
 * a lot has left. A display only; the probabilities come from a rule model that was not validated.
 */
import type { S } from "./api";

export type WeekRisk = S["WeekRiskOut"];

export const RISK_ROWS: { key: "p_frost" | "p_hard_frost" | "rain_day_share" | "p_heat"; label: string }[] = [
  { key: "p_frost", label: "Don gecesi (≤ 0 °C) olan hafta" },
  { key: "p_hard_frost", label: "Sert don (≤ −2 °C) olan hafta" },
  { key: "rain_day_share", label: "Yağışlı gün (≥ 2 mm)" },
  { key: "p_heat", label: "Sıcak gün (≥ 35 °C) olan hafta" },
];

const WEEKS_PER_YEAR = 52;

/** The weeks from today's to the lot's last day, in order. Weeks of a new marketing year are the
 *  same weeks of the climatology (it has no year); a week with no data is left out. */
export function stripWeeks(
  cal: S["RiskCalendarOut"],
  today: number,
  expiryDay: number,
): { offset: number; week: WeekRisk }[] {
  if (!cal.available || cal.today_week == null || expiryDay < today) return [];
  const byWeek = new Map((cal.weeks ?? []).map((w) => [w.week, w]));
  const count = Math.floor((expiryDay - today) / 7) + 1;
  const out: { offset: number; week: WeekRisk }[] = [];
  for (let offset = 0; offset < count; offset++) {
    const week = byWeek.get((cal.today_week + offset) % WEEKS_PER_YEAR);
    if (week) out.push({ offset, week });
  }
  return out;
}

/** 0..1 → "%12", "·" under half a percent. */
export function riskCell(p: number): string {
  return p >= 0.005 ? `%${Math.round(100 * p)}` : "·";
}
