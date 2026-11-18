/** Who holds the SIM supply (`/reports/money-supply` `held_by_group`), as shown on the Analytics page. */
export const HOLDER_GROUPS = [
  { key: "participants", label: "Yatırımcılar" },
  { key: "producer", label: "Üretici" },
  { key: "hal", label: "Hal bütçesi" },
  { key: "treasury", label: "Hazine (komisyon)" },
  { key: "admin", label: "Yönetici" },
  { key: "other", label: "Diğer" },
] as const;

export type HolderGroup = (typeof HOLDER_GROUPS)[number]["key"];

/**
 * Wei per shown group. A group the page does not know goes into "other", so the shown groups
 * always add up to `total_held` and no balance disappears from the chart.
 */
export function holderBalances(heldByGroup: Record<string, string>): Record<HolderGroup, bigint> {
  const out = Object.fromEntries(HOLDER_GROUPS.map((g) => [g.key, 0n])) as Record<HolderGroup, bigint>;
  for (const [key, wei] of Object.entries(heldByGroup)) {
    const group = (HOLDER_GROUPS.some((g) => g.key === key) ? key : "other") as HolderGroup;
    out[group] += BigInt(wei);
  }
  return out;
}
