/** Which approved shares can be claimed today. The single claim button, "Hepsini al" and the
 *  claimable total all go through `splitClaimables`, so they cannot disagree. */

/**
 * Same comparison as the contracts: `CitrusHarvestToken` refuses to mint once
 * `today > expiryDay` (`LotExpired`), so the expiry day itself is still claimable.
 */
export function canClaimLot(expiryDay: number, today: number): boolean {
  return today <= expiryDay;
}

export type ClaimShare = { lot_id: number; claimable: number };

export type ClaimSplit<T extends ClaimShare> = {
  /** Claimable now, ascending lot id. */
  claimable: T[];
  /** The lot expired: the contract will not mint it any more. */
  expired: T[];
  /** The clock or the lot is not loaded yet: neither counted nor claimable. */
  unknown: T[];
  /** Grams in `claimable` only. */
  claimableGrams: number;
  expiredGrams: number;
};

export function splitClaimables<T extends ClaimShare>(
  shares: readonly T[],
  expiryOf: (lotId: number) => number | undefined,
  today: number | undefined,
): ClaimSplit<T> {
  const split: ClaimSplit<T> = {
    claimable: [],
    expired: [],
    unknown: [],
    claimableGrams: 0,
    expiredGrams: 0,
  };
  for (const share of [...shares].sort((a, b) => a.lot_id - b.lot_id)) {
    const expiry = expiryOf(share.lot_id);
    if (today === undefined || expiry === undefined) {
      split.unknown.push(share);
    } else if (canClaimLot(expiry, today)) {
      split.claimable.push(share);
      split.claimableGrams += share.claimable;
    } else {
      split.expired.push(share);
      split.expiredGrams += share.claimable;
    }
  }
  return split;
}
