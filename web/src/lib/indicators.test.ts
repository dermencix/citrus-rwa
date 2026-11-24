import { describe, expect, it } from "vitest";

import {
  barsNeeded,
  bollinger,
  cumulativeVwap,
  ema,
  INDICATORS,
  macd,
  rsi,
  type Series,
  shortHistory,
  sma,
} from "./indicators";
import vectors from "./indicators.vectors.json";

/** Equal to the vector within float noise (the vectors are rounded to 10 decimals). */
function same(actual: Series, expected: (number | null)[]) {
  expect(actual.length).toBe(expected.length);
  actual.forEach((v, i) => {
    const e = expected[i];
    if (e === null || e === undefined) expect(v).toBeNull();
    else expect(v).toBeCloseTo(e, 9);
  });
}

describe("shared vectors (indicators.vectors.json)", () => {
  const { hand, path } = vectors;

  it("hand-checkable cases", () => {
    same(sma(hand.sma3.input, 3), hand.sma3.expected);
    same(ema(hand.ema3.input, 3), hand.ema3.expected);
    same(rsi(hand.rsi3.input, 3), hand.rsi3.expected);
    same(rsi(hand.rsi_up.input, 2), hand.rsi_up.expected);
    same(rsi(hand.rsi_flat.input, 2), hand.rsi_flat.expected);
    const bands = bollinger(hand.bollinger3.input, 3, 2);
    same(bands.middle, hand.bollinger3.expected.middle);
    same(bands.upper, hand.bollinger3.expected.upper);
    same(bands.lower, hand.bollinger3.expected.lower);
    same(cumulativeVwap(hand.vwap.prices, hand.vwap.volumes), hand.vwap.expected);
  });

  it("a 40-bar price path", () => {
    same(sma(path.input, 20), path.sma20);
    same(ema(path.input, 20), path.ema20);
    same(rsi(path.input, 14), path.rsi14);
    const m = macd(path.input, 12, 26, 9);
    same(m.macd, path.macd.macd);
    same(m.signal, path.macd.signal);
    same(m.histogram, path.macd.histogram);
    const b = bollinger(path.input, 20, 2);
    same(b.middle, path.bollinger20.middle);
    same(b.upper, path.bollinger20.upper);
    same(b.lower, path.bollinger20.lower);
  });

  it("the published RSI example, within its rounding", () => {
    const ex = vectors.published.stockcharts_rsi14;
    const first = rsi(ex.input, 14)[14];
    expect(first).not.toBeNull();
    expect(Math.abs((first ?? 0) - ex.first)).toBeLessThan(ex.tolerance);
  });
});

describe("history", () => {
  it("is null before the first value, never zero", () => {
    expect(sma([1, 2], 3)).toEqual([null, null]);
    expect(rsi([1, 2, 3], 14).every((v) => v === null)).toBe(true);
    expect(macd([1, 2, 3]).macd.every((v) => v === null)).toBe(true);
    expect(cumulativeVwap([10, 12], [0, 0])).toEqual([null, null]);
  });

  it("starts where barsNeeded says", () => {
    const values = vectors.path.input;
    for (const ind of INDICATORS) {
      const need = barsNeeded(ind.kind, { period: ind.period ?? 0 });
      const series: Series =
        ind.kind === "sma"
          ? sma(values, ind.period ?? 0)
          : ind.kind === "ema"
            ? ema(values, ind.period ?? 0)
            : ind.kind === "bollinger"
              ? bollinger(values, ind.period ?? 0).middle
              : ind.kind === "rsi"
                ? rsi(values, ind.period ?? 0)
                : ind.kind === "macd"
                  ? macd(values).signal
                  : cumulativeVwap(
                      values,
                      values.map(() => 1),
                    );
      expect(
        series.findIndex((v) => v !== null),
        ind.kind,
      ).toBe(need - 1);
    }
  });

  it("is named in the legend when short", () => {
    expect(shortHistory("RSI(14)", 9, 15)).toBe("RSI(14): yetersiz geçmiş (9/15 dolu çubuk)");
    expect(shortHistory("RSI(14)", 15, 15)).toBeNull();
  });
});

describe("properties", () => {
  const flat = Array.from({ length: 40 }, () => 25);

  it("a flat price: averages equal it, no band, RSI 50, MACD 0", () => {
    expect(sma(flat, 5).at(-1)).toBe(25);
    expect(ema(flat, 5).at(-1)).toBe(25);
    const b = bollinger(flat, 20);
    expect(b.upper.at(-1)).toBe(25);
    expect(b.lower.at(-1)).toBe(25);
    expect(rsi(flat, 14).at(-1)).toBe(50);
    expect(macd(flat).histogram.at(-1)).toBe(0);
  });

  it("EMA(1) is the price itself; RSI stays within 0..100", () => {
    const path = vectors.path.input;
    expect(ema(path, 1)).toEqual(path);
    expect(rsi(path, 14).every((v) => v === null || (v >= 0 && v <= 100))).toBe(true);
  });

  it("refuses bad periods", () => {
    expect(() => sma([1], 0)).toThrow("positive integer");
    expect(() => macd([1], 26, 12)).toThrow("fast period");
  });
});
