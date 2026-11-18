import { describe, expect, it } from "vitest";

import { HOLDER_GROUPS, holderBalances } from "./money";

describe("holderBalances", () => {
  it("shows the admin's balance and adds up to total_held", () => {
    const held = { participants: "700", producer: "200", hal: "50", treasury: "30", admin: "15", other: "5" };
    const out = holderBalances(held);
    expect(out.admin).toBe(15n);
    const total = HOLDER_GROUPS.reduce((sum, g) => sum + out[g.key], 0n);
    expect(total).toBe(1_000n);
  });

  it("puts groups the page does not know under 'other' instead of dropping them", () => {
    const out = holderBalances({ participants: "10", feeder: "4", other: "1" });
    expect(out.other).toBe(5n);
    expect(out.admin).toBe(0n);
    expect(HOLDER_GROUPS.reduce((sum, g) => sum + out[g.key], 0n)).toBe(15n);
  });
});
