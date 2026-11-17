import { describe, expect, it } from "vitest";

import { canClaimLot, splitClaimables } from "./claims";

// Lot 1 expires on day 130 (still active on day 120), lot 2 expired on day 110.
const EXPIRY = new Map([
  [1, 130],
  [2, 110],
  [3, 120],
]);
const expiryOf = (lotId: number) => EXPIRY.get(lotId);

describe("canClaimLot", () => {
  it("matches the contract: the expiry day itself is still claimable, the day after is not", () => {
    // CitrusHarvestToken: LotExpired when today > expiryDay.
    expect(canClaimLot(120, 119)).toBe(true);
    expect(canClaimLot(120, 120)).toBe(true);
    expect(canClaimLot(120, 121)).toBe(false);
  });
});

describe("splitClaimables", () => {
  it("counts only active lots; the expired share is listed apart and not claimable", () => {
    const split = splitClaimables(
      [
        { lot_id: 2, claimable: 20_000 },
        { lot_id: 1, claimable: 51_429 },
      ],
      expiryOf,
      120,
    );
    expect(split.claimable).toEqual([{ lot_id: 1, claimable: 51_429 }]);
    expect(split.expired).toEqual([{ lot_id: 2, claimable: 20_000 }]);
    expect(split.claimableGrams).toBe(51_429);
    expect(split.expiredGrams).toBe(20_000);
    expect(split.unknown).toEqual([]);
  });

  it("the batch and the single buttons use the same rule", () => {
    const shares = [1, 2, 3].map((lot_id) => ({ lot_id, claimable: 1_000 }));
    const today = 120;
    const batch = splitClaimables(shares, expiryOf, today).claimable.map((s) => s.lot_id);
    const single = shares.filter((s) => canClaimLot(expiryOf(s.lot_id)!, today)).map((s) => s.lot_id);
    expect(batch).toEqual(single);
    expect(batch).toEqual([1, 3]);
  });

  it("on the expiry day the lot still counts; a day later it moves to expired", () => {
    const share = [{ lot_id: 3, claimable: 7_000 }];
    expect(splitClaimables(share, expiryOf, 120).claimableGrams).toBe(7_000);
    const after = splitClaimables(share, expiryOf, 121);
    expect(after.claimableGrams).toBe(0);
    expect(after.expired).toEqual(share);
  });

  it("neither counts nor offers a share while the clock or the lot is unknown", () => {
    const shares = [
      { lot_id: 1, claimable: 1_000 },
      { lot_id: 9, claimable: 2_000 },
    ];
    expect(splitClaimables(shares, expiryOf, undefined)).toMatchObject({
      claimable: [],
      unknown: shares,
      claimableGrams: 0,
    });
    expect(splitClaimables(shares, expiryOf, 120)).toMatchObject({
      claimable: [{ lot_id: 1 }],
      unknown: [{ lot_id: 9 }],
      claimableGrams: 1_000,
    });
  });
});
