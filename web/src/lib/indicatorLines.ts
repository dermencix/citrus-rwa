/**
 * The chart's indicator lines (M8.3): the settings the user picked, applied to a source series (the
 * Hal reference, or the candles' closes), as chart lines with their pane. Pure.
 *
 * Indicators read the filled bars only (see `indicators.ts`); a value that is not defined yet is
 * left out (a gap), and the legend says why: "yetersiz geçmiş (9/15 dolu çubuk)".
 */
import type { S } from "./api";
import type { ValuePoint } from "./candles";
import { dayToTime } from "./candles";
import {
  barsNeeded,
  bollinger,
  cumulativeVwap,
  ema,
  type IndicatorKind,
  MACD_FAST,
  MACD_SIGNAL,
  MACD_SLOW,
  macd,
  rsi,
  type Series,
  shortHistory,
  sma,
} from "./indicators";
import { gramsToChartKg, weiPerGramToChartPrice } from "./units";

export type Source = "reference" | "candles";
export type PeriodKind = "sma" | "ema" | "bollinger" | "rsi";

export interface IndicatorSettings {
  source: Source;
  on: Record<IndicatorKind, boolean>;
  period: Record<PeriodKind, number>;
}

/** M8 plan §5: on the Hal reference (a value every day), a moving average to start with. */
export const DEFAULT_SETTINGS: IndicatorSettings = {
  source: "reference",
  on: { sma: true, ema: false, bollinger: false, vwap: false, rsi: false, macd: false },
  period: { sma: 20, ema: 20, bollinger: 20, rsi: 14 },
};

export const COLORS: Record<IndicatorKind, string> = {
  sma: "#7c3aed",
  ema: "#0d9488",
  bollinger: "#a8a29e",
  vwap: "#92400e",
  rsi: "#7c3aed",
  macd: "#0d9488",
};
const SIGNAL = "#ea580c";
const GUIDE = "#d6d3d1";

export interface IndicatorLine {
  key: string;
  pane: number; // 0: the price pane
  kind: "line" | "histogram";
  color: string;
  dashed?: boolean;
  points: ValuePoint[];
}

export interface IndicatorView {
  lines: IndicatorLine[];
  notes: string[]; // "RSI(14): yetersiz geçmiş (9/15 dolu çubuk)"
  panes: number; // panes under the price pane
}

export function label(kind: IndicatorKind, s: IndicatorSettings): string {
  switch (kind) {
    case "sma":
      return `SMA(${s.period.sma})`;
    case "ema":
      return `EMA(${s.period.ema})`;
    case "bollinger":
      return `Bollinger(${s.period.bollinger}, 2)`;
    case "rsi":
      return `RSI(${s.period.rsi})`;
    case "macd":
      return `MACD(${MACD_FAST}, ${MACD_SLOW}, ${MACD_SIGNAL})`;
    case "vwap":
      return "VWAP (birikimli)";
  }
}

function points(times: (string | number)[], values: Series): ValuePoint[] {
  const out: ValuePoint[] = [];
  values.forEach((v, i) => {
    const time = times[i];
    if (v !== null && time !== undefined) out.push({ time, value: v });
  });
  return out;
}

/** The source series of the indicators: the reference as drawn, or the candles' closes. */
export function sourcePoints(
  s: IndicatorSettings,
  reference: ValuePoint[],
  candles: S["CandleOut"][],
  start: Date | null,
): ValuePoint[] {
  if (s.source === "reference") return reference;
  return candles.map((c) => ({ time: dayToTime(c.day, start), value: weiPerGramToChartPrice(c.close) }));
}

export function indicatorLines(
  s: IndicatorSettings,
  source: ValuePoint[],
  candles: S["CandleOut"][],
  start: Date | null,
): IndicatorView {
  const times = source.map((p) => p.time);
  const values = source.map((p) => p.value);
  const lines: IndicatorLine[] = [];
  const notes: string[] = [];
  const short = (kind: IndicatorKind, have: number) => {
    const note = shortHistory(
      label(kind, s),
      have,
      barsNeeded(kind, { period: s.period[kind as PeriodKind] ?? 0 }),
    );
    if (note) notes.push(note);
  };

  if (s.on.sma) {
    short("sma", values.length);
    lines.push({
      key: "sma",
      pane: 0,
      kind: "line",
      color: COLORS.sma,
      points: points(times, sma(values, s.period.sma)),
    });
  }
  if (s.on.ema) {
    short("ema", values.length);
    lines.push({
      key: "ema",
      pane: 0,
      kind: "line",
      color: COLORS.ema,
      points: points(times, ema(values, s.period.ema)),
    });
  }
  if (s.on.bollinger) {
    short("bollinger", values.length);
    const b = bollinger(values, s.period.bollinger, 2);
    for (const [key, series, dashed] of [
      ["bbUpper", b.upper, true],
      ["bbMiddle", b.middle, false],
      ["bbLower", b.lower, true],
    ] as const) {
      lines.push({
        key,
        pane: 0,
        kind: "line",
        color: COLORS.bollinger,
        dashed,
        points: points(times, series),
      });
    }
  }
  if (s.on.vwap) {
    // The trades' own VWAP: from the candles (their VWAP and volume), whatever the source is.
    if (candles.length === 0) notes.push(`${label("vwap", s)}: bu aralıkta işlem yok`);
    const vwap = cumulativeVwap(
      candles.map((c) => weiPerGramToChartPrice(c.vwap)),
      candles.map((c) => gramsToChartKg(c.volume)),
    );
    lines.push({
      key: "vwap",
      pane: 0,
      kind: "line",
      color: COLORS.vwap,
      dashed: true,
      points: points(
        candles.map((c) => dayToTime(c.day, start)),
        vwap,
      ),
    });
  }
  let pane = 0;
  if (s.on.rsi) {
    pane += 1;
    short("rsi", values.length);
    const r = points(times, rsi(values, s.period.rsi));
    lines.push({ key: "rsi", pane, kind: "line", color: COLORS.rsi, points: r });
    for (const level of [70, 30]) {
      lines.push({
        key: `rsi${level}`,
        pane,
        kind: "line",
        color: GUIDE,
        dashed: true,
        points: r.map((p) => ({ time: p.time, value: level })),
      });
    }
  }
  if (s.on.macd) {
    pane += 1;
    short("macd", values.length);
    const m = macd(values, MACD_FAST, MACD_SLOW, MACD_SIGNAL);
    lines.push({
      key: "macdHist",
      pane,
      kind: "histogram",
      color: GUIDE,
      points: points(times, m.histogram),
    });
    lines.push({ key: "macd", pane, kind: "line", color: COLORS.macd, points: points(times, m.macd) });
    lines.push({ key: "macdSignal", pane, kind: "line", color: SIGNAL, points: points(times, m.signal) });
  }
  return { lines, notes, panes: pane };
}
