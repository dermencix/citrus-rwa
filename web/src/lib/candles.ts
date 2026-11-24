/**
 * The trading terminal's chart data (M8.2, ADR-0012): the API's candles, trades, reference prices
 * and forecast turned into Lightweight Charts series. Pure.
 *
 * Time is the sim calendar: day `d` is the scenario's start date plus `d` days, given to the chart
 * as a business day ('YYYY-MM-DD'). Without a start date (no scenario) a day is `d` × 86 400
 * seconds after 1970-01-01, which the chart shows as dates too. A period without a trade has no
 * candle; nothing is filled in. Prices are SIM/kg and volumes kg, for display only.
 */
import type { S } from "./api";
import { gramsToChartKg, weiPerGramToChartPrice } from "./units";

export type ChartTime = string | number;
export type Interval = "day" | "week" | "month";

export interface CandlePoint {
  time: ChartTime;
  open: number;
  high: number;
  low: number;
  close: number;
}
export interface ValuePoint {
  time: ChartTime;
  value: number;
}
export interface VolumePoint extends ValuePoint {
  color: string;
}

const DAY_MS = 86_400_000;
export const UP = "#15803d"; // leaf-700
export const DOWN = "#b91c1c"; // red-700

/** Day 0 of the sim calendar, from the clock (`date` is today's date). */
export function startDate(clock: { day: number; date?: string | null } | undefined): Date | null {
  if (!clock?.date) return null;
  return new Date(Date.parse(`${clock.date}T00:00:00Z`) - clock.day * DAY_MS);
}

export function dayToTime(day: number, start: Date | null): ChartTime {
  if (start === null) return day * 86_400;
  return new Date(start.getTime() + day * DAY_MS).toISOString().slice(0, 10);
}

/** The first sim day of the period `day` falls in (never before day 0): the same rule as the API's
 *  `marketdata.period_start` (calendar week from Monday, calendar month; blocks of 7 and 30 days
 *  without a start date). */
export function periodStart(day: number, interval: Interval, start: Date | null): number {
  if (interval === "day") return day;
  if (start === null) {
    const size = interval === "week" ? 7 : 30;
    return day - (day % size);
  }
  const d = new Date(start.getTime() + day * DAY_MS);
  const back = interval === "week" ? (d.getUTCDay() + 6) % 7 : d.getUTCDate() - 1;
  return Math.max(0, day - back);
}

/** Sorted by day with one point per day (the last wins): the chart needs strictly rising times. */
function byDay<T extends { day: number }>(points: T[]): T[] {
  const last = new Map<number, T>();
  for (const p of points) last.set(p.day, p);
  return [...last.values()].sort((a, b) => a.day - b.day);
}

export function candlePoints(candles: S["CandleOut"][], start: Date | null): CandlePoint[] {
  return byDay(candles).map((c) => ({
    time: dayToTime(c.day, start),
    open: weiPerGramToChartPrice(c.open),
    high: weiPerGramToChartPrice(c.high),
    low: weiPerGramToChartPrice(c.low),
    close: weiPerGramToChartPrice(c.close),
  }));
}

export function volumePoints(candles: S["CandleOut"][], start: Date | null): VolumePoint[] {
  return byDay(candles).map((c) => ({
    time: dayToTime(c.day, start),
    value: gramsToChartKg(c.volume),
    color: BigInt(c.close) >= BigInt(c.open) ? `${UP}66` : `${DOWN}66`,
  }));
}

/** The product index: each period's VWAP over all the product's lots. */
export function vwapPoints(candles: S["CandleOut"][], start: Date | null): ValuePoint[] {
  return byDay(candles).map((c) => ({
    time: dayToTime(c.day, start),
    value: weiPerGramToChartPrice(c.vwap),
  }));
}

/** The Hal reference of one crop and grade, up to today (the API cuts it there). */
export function referencePoints(
  prices: S["PricesOut"] | undefined,
  cropId: number,
  grade: number,
  start: Date | null,
  interval: Interval = "day",
): ValuePoint[] {
  const series = prices?.series.find((s) => s.crop_id === cropId && s.grade === grade);
  if (!series) return [];
  // One point per period (its last price), on the period's first day like the candles: daily
  // points would put a slot per day on the time scale and squeeze weekly candles.
  const points = byDay(series.points).map((p) => ({ ...p, day: periodStart(p.day, interval, start) }));
  return byDay(points).map((p) => ({
    time: dayToTime(p.day, start),
    value: weiPerGramToChartPrice(p.price_per_gram),
  }));
}

export const FORECAST_GRADE = 2; // M6.1 forecasts the grade-B reference

/** The M6.1 fan (80% interval and median) from the origin week, or null when there is none for
 *  this grade. */
export function fanLines(
  forecast: S["ForecastOut"] | undefined,
  grade: number,
  start: Date | null,
  interval: Interval = "day",
): { lo: ValuePoint[]; mid: ValuePoint[]; hi: ValuePoint[] } | null {
  if (grade !== FORECAST_GRADE || !forecast?.available) return null;
  if (forecast.origin_day == null || forecast.origin_price_per_gram == null) return null;
  const origin = weiPerGramToChartPrice(forecast.origin_price_per_gram);
  const at = (day: number) => periodStart(day, interval, start);
  const points = byDay([
    { day: at(forecast.origin_day), lo: origin, mid: origin, hi: origin },
    ...(forecast.points ?? []).map((p) => ({
      day: at(p.target_day),
      lo: weiPerGramToChartPrice(p.q10),
      mid: weiPerGramToChartPrice(p.q50),
      hi: weiPerGramToChartPrice(p.q90),
    })),
  ]);
  const line = (k: "lo" | "mid" | "hi") =>
    points.map((p) => ({ time: dayToTime(p.day, start), value: p[k] }));
  return { lo: line("lo"), mid: line("mid"), hi: line("hi") };
}

export interface TradePoint extends ValuePoint {
  time: number; // the trade's number in the list, from 1: the intraday view is an order, not a clock
  day: number;
  trade: S["SpotTradeOut"];
}

/** The trade view: every trade one point, in engine order. */
export function tradePoints(trades: S["SpotTradeOut"][]): TradePoint[] {
  return [...trades]
    .sort((a, b) => a.fill_id - b.fill_id)
    .map((t, i) => ({ time: i + 1, value: weiPerGramToChartPrice(t.price_per_gram), day: t.day, trade: t }));
}

/** A one-line text summary of the candles, for screen readers and tests (the chart is a canvas). */
export function candleSummary(candles: S["CandleOut"][]): string {
  const last = candles.at(-1);
  if (last === undefined) return "Bu aralıkta işlem yok.";
  const trades = candles.reduce((n, c) => n + c.trades, 0);
  const grams = candles.reduce((n, c) => n + c.volume, 0);
  const price = weiPerGramToChartPrice(last.close).toLocaleString("tr-TR", { minimumFractionDigits: 2 });
  return `${candles.length} mum · ${trades} işlem · ${gramsToChartKg(grams).toLocaleString("tr-TR", { maximumFractionDigits: 1 })} kg · son ${price} SIM/kg`;
}
