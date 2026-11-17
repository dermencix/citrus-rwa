import { describe, expect, it } from "vitest";

import {
  formatKg,
  formatSim,
  formatSimPerKg,
  parseKgToGrams,
  parseSim,
  simPerKgToWeiPerGram,
  weiRatio,
} from "./units";

describe("kg <-> grams", () => {
  it("formats grams as Turkish kg without rounding", () => {
    expect(formatKg(73_470)).toBe("73,47 kg");
    expect(formatKg(21_429)).toBe("21,429 kg");
    expect(formatKg(1_234_567)).toBe("1.234,567 kg");
    expect(formatKg(0)).toBe("0 kg");
  });

  it("parses both decimal styles and keeps gram precision", () => {
    expect(parseKgToGrams("30")).toBe(30_000n);
    expect(parseKgToGrams("30,5")).toBe(30_500n);
    expect(parseKgToGrams("1.234,567")).toBe(1_234_567n);
    expect(parseKgToGrams("0.001")).toBe(1n);
  });

  it("rejects sub-gram and malformed input", () => {
    expect(() => parseKgToGrams("1,0001")).toThrow();
    expect(() => parseKgToGrams("abc")).toThrow();
    expect(() => parseKgToGrams("-1")).toThrow();
  });
});

describe("SIM", () => {
  it("formats wei exactly", () => {
    expect(formatSim(742_500_000_000_000_000_000n)).toBe("742,5 SIM");
    expect(formatSim("12000000000000000000")).toBe("12 SIM");
  });

  it("parses SIM to wei", () => {
    expect(parseSim("1200")).toBe(1_200n * 10n ** 18n);
    expect(parseSim("7,5")).toBe(75n * 10n ** 17n);
  });

  it("keeps 18 decimals exactly and rejects more instead of rounding", () => {
    expect(parseSim("0.000000000000000001")).toBe(1n);
    expect(() => parseSim("0.0000000000000000019")).toThrow("En fazla 18 ondalık");
    expect(() => simPerKgToWeiPerGram("1.0000000000000000001")).toThrow("En fazla 18 ondalık");
  });

  it("converts SIM/kg to wei/g and back (M1 example: 25 SIM/kg)", () => {
    const perGram = simPerKgToWeiPerGram("25");
    expect(perGram).toBe(25_000_000_000_000_000n);
    expect(perGram * 30_000n).toBe(750n * 10n ** 18n);
    expect(formatSimPerKg(perGram)).toBe("25 SIM/kg");
  });

  it("rejects prices that are not a whole number of wei per gram", () => {
    expect(() => simPerKgToWeiPerGram("0.000000000000000001")).toThrow();
  });
});

describe("weiRatio", () => {
  it("divides wei amounts exactly to two decimals", () => {
    expect(weiRatio(15_384n * 10n ** 18n, 1_200n * 10n ** 18n)).toBe(12.82);
    expect(weiRatio("500", "1000")).toBe(0.5);
    expect(() => weiRatio(1n, 0n)).toThrow();
  });
});
