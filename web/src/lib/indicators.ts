/**
 * Technical indicators of the trading terminal (M8.3, ADR-0012). Pure; display only: they read the
 * chart's numbers (SIM/kg) and decide nothing.
 *
 * Every function takes the values of the *filled* bars in time order (a period without a trade has
 * no bar, so it is not counted) and returns one value per input, `null` where the history is too
 * short. Nothing is made up for the missing part. The definitions are fixed, so that a Python port
 * (the first bot or AI trader that uses them) gives the same numbers with the same vectors
 * (`indicators.vectors.json`):
 *
 * - SMA(n): the mean of the last n values; from the n-th value on.
 * - EMA(n): α = 2 / (n + 1), started with the SMA of the first n values (at the n-th value).
 * - RSI(n), Wilder: the first average gain and loss are the means of the first n changes; then
 *   avg = (avg · (n − 1) + change) / n. RSI = 100 − 100 / (1 + gain / loss); 100 when there was no
 *   loss, 50 when the price did not move at all. From the (n + 1)-th value on.
 * - MACD(fast, slow, signal): EMA(fast) − EMA(slow); its signal line is the EMA(signal) of the MACD
 *   values (started where the MACD starts); histogram = MACD − signal.
 * - Bollinger(n, k): SMA(n) ± k · the population standard deviation of the same n values.
 * - VWAP (cumulative): Σ price·volume / Σ volume from the first bar, over bars with volume.
 */

export type Series = (number | null)[];

export function sma(values: number[], n: number): Series {
  check(n);
  const out: Series = [];
  let sum = 0;
  values.forEach((v, i) => {
    sum += v;
    if (i >= n) sum -= values[i - n] ?? 0;
    out.push(i >= n - 1 ? sum / n : null);
  });
  return out;
}

export function ema(values: number[], n: number): Series {
  check(n);
  const alpha = 2 / (n + 1);
  const out: Series = [];
  let prev: number | null = null;
  values.forEach((v, i) => {
    if (i < n - 1) {
      out.push(null);
      return;
    }
    prev = prev === null ? mean(values.slice(0, n)) : alpha * v + (1 - alpha) * prev;
    out.push(prev);
  });
  return out;
}

export function rsi(values: number[], n: number): Series {
  check(n);
  const out: Series = values.map(() => null);
  if (values.length <= n) return out;
  const changes = values.slice(1).map((v, i) => v - (values[i] ?? v));
  let gain = mean(changes.slice(0, n).map((c) => Math.max(c, 0)));
  let loss = mean(changes.slice(0, n).map((c) => Math.max(-c, 0)));
  out[n] = rsiOf(gain, loss);
  for (let i = n; i < changes.length; i++) {
    const c = changes[i] ?? 0;
    gain = (gain * (n - 1) + Math.max(c, 0)) / n;
    loss = (loss * (n - 1) + Math.max(-c, 0)) / n;
    out[i + 1] = rsiOf(gain, loss);
  }
  return out;
}

function rsiOf(gain: number, loss: number): number {
  if (loss === 0) return gain === 0 ? 50 : 100;
  return 100 - 100 / (1 + gain / loss);
}

export interface Macd {
  macd: Series;
  signal: Series;
  histogram: Series;
}

export function macd(values: number[], fast = 12, slow = 26, signal = 9): Macd {
  if (fast >= slow) throw new Error("MACD: the fast period must be shorter than the slow one");
  const f = ema(values, fast);
  const s = ema(values, slow);
  const line: Series = values.map((_, i) => {
    const a = f[i];
    const b = s[i];
    return a == null || b == null ? null : a - b;
  });
  const first = line.findIndex((v) => v !== null);
  const sig: Series = values.map(() => null);
  if (first >= 0) {
    const defined = line.slice(first) as number[];
    ema(defined, signal).forEach((v, i) => {
      sig[first + i] = v;
    });
  }
  const histogram = line.map((v, i) => {
    const g = sig[i];
    return v == null || g == null ? null : v - g;
  });
  return { macd: line, signal: sig, histogram };
}

export interface Bands {
  middle: Series;
  upper: Series;
  lower: Series;
}

export function bollinger(values: number[], n = 20, k = 2): Bands {
  const middle = sma(values, n);
  const width = values.map((_, i) => {
    const m = middle[i];
    if (m == null) return null;
    const window = values.slice(i - n + 1, i + 1);
    return k * Math.sqrt(mean(window.map((v) => (v - m) ** 2)));
  });
  return {
    middle,
    upper: middle.map((m, i) => (m == null ? null : m + (width[i] ?? 0))),
    lower: middle.map((m, i) => (m == null ? null : m - (width[i] ?? 0))),
  };
}

export function cumulativeVwap(prices: number[], volumes: number[]): Series {
  let notional = 0;
  let volume = 0;
  return prices.map((p, i) => {
    const v = volumes[i] ?? 0;
    notional += p * v;
    volume += v;
    return volume > 0 ? notional / volume : null;
  });
}

/** How many filled bars an indicator needs before its first value. */
export function barsNeeded(kind: IndicatorKind, p: IndicatorParams): number {
  switch (kind) {
    case "sma":
    case "ema":
    case "bollinger":
      return p.period;
    case "rsi":
      return p.period + 1;
    case "macd":
      return MACD_SLOW + MACD_SIGNAL - 1;
    case "vwap":
      return 1;
  }
}

export type IndicatorKind = "sma" | "ema" | "bollinger" | "vwap" | "rsi" | "macd";
export interface IndicatorParams {
  period: number;
}

export const MACD_FAST = 12;
export const MACD_SLOW = 26;
export const MACD_SIGNAL = 9;

export const INDICATORS: { kind: IndicatorKind; label: string; period: number | null; pane: 0 | 1 }[] = [
  { kind: "sma", label: "SMA", period: 20, pane: 0 },
  { kind: "ema", label: "EMA", period: 20, pane: 0 },
  { kind: "bollinger", label: "Bollinger (2σ)", period: 20, pane: 0 },
  { kind: "vwap", label: "VWAP (birikimli)", period: null, pane: 0 },
  { kind: "rsi", label: "RSI", period: 14, pane: 1 },
  { kind: "macd", label: `MACD (${MACD_FAST}, ${MACD_SLOW}, ${MACD_SIGNAL})`, period: null, pane: 1 },
];

/** "RSI(14): yetersiz geçmiş (9/15 dolu çubuk)" or null when there is enough history. */
export function shortHistory(label: string, have: number, need: number): string | null {
  return have >= need ? null : `${label}: yetersiz geçmiş (${have}/${need} dolu çubuk)`;
}

function mean(values: number[]): number {
  return values.reduce((a, b) => a + b, 0) / values.length;
}

function check(n: number) {
  if (!Number.isInteger(n) || n < 1) throw new Error("period must be a positive integer");
}
