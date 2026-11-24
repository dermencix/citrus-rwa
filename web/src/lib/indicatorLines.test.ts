import { describe, expect, it } from "vitest";

import type { S } from "./api";
import { DEFAULT_SETTINGS, type IndicatorSettings, indicatorLines, sourcePoints } from "./indicatorLines";

const P = 10n ** 13n;
const wei = (cents: number) => (BigInt(cents) * P).toString();
const candle = (day: number, close: number, volume: number): S["CandleOut"] => ({
  day,
  date: null,
  open: wei(close),
  high: wei(close),
  low: wei(close),
  close: wei(close),
  vwap: wei(close),
  volume,
  notional: "0",
  trades: 1,
  lots: 1,
  pending: 0,
});
const reference = Array.from({ length: 30 }, (_, i) => ({ time: i * 86_400, value: 20 + (i % 5) }));
const with_ = (
  on: Partial<IndicatorSettings["on"]>,
  rest: Partial<IndicatorSettings> = {},
): IndicatorSettings => ({
  ...DEFAULT_SETTINGS,
  ...rest,
  on: { ...DEFAULT_SETTINGS.on, sma: false, ...on },
});

describe("indicator lines", () => {
  it("default: an SMA(20) on the reference, in the price pane", () => {
    const view = indicatorLines(DEFAULT_SETTINGS, reference, [], null);
    expect(view.lines.map((l) => [l.key, l.pane])).toEqual([["sma", 0]]);
    expect(view.lines[0]?.points).toHaveLength(11); // 30 bars, the first value at the 20th
    expect(view.panes).toBe(0);
    expect(view.notes).toEqual([]);
  });

  it("RSI and MACD get a pane each, in that order; Bollinger three lines", () => {
    const view = indicatorLines(with_({ rsi: true, macd: true, bollinger: true }), reference, [], null);
    expect(view.panes).toBe(2);
    const pane = Object.fromEntries(view.lines.map((l) => [l.key, l.pane]));
    expect(pane).toMatchObject({
      bbUpper: 0,
      bbMiddle: 0,
      bbLower: 0,
      rsi: 1,
      rsi70: 1,
      macd: 2,
      macdSignal: 2,
    });
    expect(view.lines.find((l) => l.key === "macdHist")?.kind).toBe("histogram");
    // 30 bars: MACD(12, 26, 9) needs 34, so it says so instead of drawing a made-up line.
    expect(view.notes).toEqual(["MACD(12, 26, 9): yetersiz geçmiş (30/34 dolu çubuk)"]);
    expect(view.lines.find((l) => l.key === "macdSignal")?.points).toEqual([]);
  });

  it("the source can be the candles' closes; VWAP always reads the trades", () => {
    const candles = [candle(1, 2500, 2_000), candle(2, 2600, 6_000)];
    const settings = with_({ vwap: true, rsi: true }, { source: "candles" });
    const source = sourcePoints(settings, reference, candles, null);
    expect(source).toEqual([
      { time: 86_400, value: 25 },
      { time: 172_800, value: 26 },
    ]);
    const view = indicatorLines(settings, source, candles, null);
    expect(view.lines.find((l) => l.key === "vwap")?.points.map((p) => p.value)).toEqual([25, 25.75]);
    expect(view.notes).toEqual(["RSI(14): yetersiz geçmiş (2/15 dolu çubuk)"]);
    expect(indicatorLines(with_({ vwap: true }), reference, [], null).notes).toEqual([
      "VWAP (birikimli): bu aralıkta işlem yok",
    ]);
  });
});
