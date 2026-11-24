/**
 * Unit conversions. On chain and in the API everything is an integer: grams and SIM-wei.
 * The UI shows kg and SIM. No floating point anywhere: values are bigint and strings.
 */
import { formatUnits, parseUnits } from "viem";

export const GRAMS_PER_KG = 1000n;
export const SIM_DECIMALS = 18;

/** Groups the integer part with dots and uses a comma for decimals (tr-TR). */
function localize(decimal: string, maxFractionDigits: number): string {
  const negative = decimal.startsWith("-");
  const [intPart = "0", fracPart = ""] = (negative ? decimal.slice(1) : decimal).split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const frac = fracPart.slice(0, maxFractionDigits).replace(/0+$/, "");
  return `${negative ? "-" : ""}${grouped}${frac ? `,${frac}` : ""}`;
}

/** Accepts "1.234,5" or "1234.5" style input; returns a plain "1234.5" decimal string. */
function normalizeDecimal(input: string): string {
  const trimmed = input.trim().replace(/\s/g, "");
  if (!/^\d[\d.,]*$/.test(trimmed)) throw new Error("Geçersiz sayı");
  const lastComma = trimmed.lastIndexOf(",");
  if (lastComma >= 0) {
    // Turkish style: dots are thousand separators, the comma is the decimal point.
    return trimmed.replace(/\./g, "").replace(",", ".");
  }
  return trimmed;
}

export function formatKg(grams: bigint | number): string {
  return `${localize(formatUnits(BigInt(grams), 3), 3)} kg`;
}

export function parseKgToGrams(kg: string): bigint {
  const value = normalizeDecimal(kg);
  const [, frac = ""] = value.split(".");
  if (frac.length > 3) throw new Error("En fazla 3 ondalık (gram hassasiyeti)");
  return parseUnits(value, 3);
}

export function formatSim(wei: bigint | string, maxFractionDigits = 4): string {
  return `${localize(formatUnits(BigInt(wei), SIM_DECIMALS), maxFractionDigits)} SIM`;
}

/** Rejects more than 18 decimals instead of rounding (like grams in `parseKgToGrams`). */
export function parseSim(sim: string): bigint {
  const value = normalizeDecimal(sim);
  const [, frac = ""] = value.split(".");
  if (frac.length > SIM_DECIMALS) throw new Error(`En fazla ${SIM_DECIMALS} ondalık (wei hassasiyeti)`);
  return parseUnits(value, SIM_DECIMALS);
}

/** "25" SIM/kg -> 25e15 wei/g. Rejects prices that are not a whole number of wei per gram. */
export function simPerKgToWeiPerGram(simPerKg: string): bigint {
  const weiPerKg = parseSim(simPerKg);
  if (weiPerKg % GRAMS_PER_KG !== 0n) throw new Error("Fiyat gram başına tam wei'ye bölünmüyor");
  return weiPerKg / GRAMS_PER_KG;
}

export function formatSimPerKg(weiPerGram: bigint | string): string {
  return `${formatSim(BigInt(weiPerGram) * GRAMS_PER_KG)}/kg`;
}

export function shortAddress(address: string): string {
  return `${address.slice(0, 6)}…${address.slice(-4)}`;
}

export function shortHash(hash: string): string {
  return `${hash.slice(0, 10)}…${hash.slice(-6)}`;
}

const WEI_PER_MILLI_SIM = 10n ** 15n;

/** Chart geometry needs plain numbers: whole milli-SIM stays an exact integer (no float math). */
export function weiToMilliSim(wei: bigint | string): number {
  return Number(BigInt(wei) / WEI_PER_MILLI_SIM);
}

export function formatMilliSim(milli: number): string {
  return formatSim(BigInt(Math.round(milli)) * WEI_PER_MILLI_SIM, 2);
}

/** a / b of two wei amounts, to two decimals (exact integer division first). */
export function weiRatio(a: bigint | string, b: bigint | string): number {
  const den = BigInt(b);
  if (den <= 0n) throw new Error("ratio needs a positive denominator");
  return Number((BigInt(a) * 100n) / den) / 100;
}

const WEI_PER_GRAM_PER_TICK = 10n ** 13n; // 0.01 SIM/kg

/** A price for the chart's axis (SIM/kg), cut to the exchange's 0.01 SIM/kg tick: display only. */
export function weiPerGramToChartPrice(weiPerGram: bigint | string): number {
  return Number(BigInt(weiPerGram) / WEI_PER_GRAM_PER_TICK) / 100;
}

/** Grams as kg for the chart's volume axis: display only. */
export function gramsToChartKg(grams: number): number {
  return grams / 1000;
}
