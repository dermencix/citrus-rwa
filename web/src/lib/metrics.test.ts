import { describe, expect, it } from "vitest";

import {
  formatBps,
  formatDuration,
  formatKgFloat,
  formatShare,
  hasBook,
  MISSING,
  productQuality,
} from "./metrics";
import type { Metrics, ProductQuality } from "./metrics";

const quality = (over: Partial<ProductQuality>): ProductQuality =>
  ({
    crop_id: 1,
    grade: 1,
    observed: 10,
    two_sided_share: 0.5,
    ...over,
  }) as ProductQuality;

describe("metrics formatting", () => {
  it("shows shares, bps and kg in Turkish", () => {
    expect(formatShare(0.304)).toBe("%30");
    expect(formatBps(80)).toBe("%0,80");
    expect(formatBps(-52.76)).toBe("-%0,53");
    expect(formatKgFloat(24.857)).toBe("24,9 kg");
  });

  it("marks what is not defined instead of showing zero", () => {
    expect(formatShare(null)).toBe(MISSING);
    expect(formatBps(undefined)).toBe(MISSING);
    expect(formatDuration(null, "second")).toBe(MISSING);
  });

  it("says durations in the tape's unit", () => {
    expect(formatDuration(3, "second")).toBe("3,0 sn");
    expect(formatDuration(12, "event")).toBe("12 olay");
    expect(formatDuration(1, "round")).toBe("1 tur");
  });

  it("finds the product and knows when there is a book to speak of", () => {
    const m = { products: [quality({ crop_id: 2 })] } as unknown as Metrics;
    expect(productQuality(m, 2, 1)?.crop_id).toBe(2);
    expect(productQuality(m, 1, 1)).toBeUndefined();
    expect(hasBook(quality({}))).toBe(true);
    expect(hasBook(quality({ observed: 0 }))).toBe(false);
    expect(hasBook(quality({ two_sided_share: null }))).toBe(false);
    expect(hasBook(undefined)).toBe(false);
  });
});
