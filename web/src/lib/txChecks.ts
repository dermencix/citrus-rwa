/**
 * Read-only "already satisfied?" checks for `txStep(..., { alreadyDone })`. Each one reads the
 * chain right before its step would be signed (and again when an interrupted flow resumes), so a
 * step done elsewhere or by an earlier run is marked as such and not sent twice.
 */
import type { Abi, Address } from "viem";

import type { StepContext } from "./useTx";

type Contract = { abi: Abi; address: Address };
type Check = (ctx: StepContext) => Promise<boolean>;

/** `SeasonState` order in CitrusSeasonManager. */
const SEASON_STATE = { None: 0, Open: 1, Snapshotting: 2, Locked: 3, Harvesting: 4, Finalized: 5 } as const;

/** ERC-721 / ERC-1155 `setApprovalForAll(operator, true)`. */
export const approvedForAll =
  (token: Contract, operator: Address): Check =>
  async (ctx) =>
    (await ctx.read({ ...token, functionName: "isApprovedForAll", args: [ctx.account, operator] })) === true;

/** ERC-20 `approve(spender, amount)`: enough allowance already. */
export const allowanceAtLeast =
  (token: Contract, spender: Address, amount: bigint): Check =>
  async (ctx) =>
    ((await ctx.read({ ...token, functionName: "allowance", args: [ctx.account, spender] })) as bigint) >=
    amount;

/** `claimBatch(lotIds)`: nothing left to claim in any of these lots. */
export const nothingToClaim =
  (seasons: Contract, lotIds: readonly bigint[]): Check =>
  async (ctx) => {
    for (const lotId of lotIds) {
      const left = (await ctx.read({
        ...seasons,
        functionName: "claimable",
        args: [lotId, ctx.account],
      })) as bigint;
      if (left > 0n) return false;
    }
    return true;
  };

type TreeSeason = { beneficiary: Address; harvestDay: number; planned: boolean };

const treeSeason = (ctx: StepContext, seasons: Contract, seasonId: bigint, treeId: bigint) =>
  ctx.read({ ...seasons, functionName: "getTreeSeason", args: [seasonId, treeId] }) as Promise<TreeSeason>;

/** `snapshotBatch(seasonId, treeIds)`: every tree's beneficiary is recorded. */
export const treesSnapshotted =
  (seasons: Contract, seasonId: bigint, treeIds: readonly bigint[]): Check =>
  async (ctx) => {
    for (const treeId of treeIds) {
      const ts = await treeSeason(ctx, seasons, seasonId, treeId);
      if (/^0x0{40}$/i.test(ts.beneficiary)) return false;
    }
    return true;
  };

/** `chooseHarvestDays` / `producerSetHarvestDays`: every tree already has exactly this day. */
export const harvestDaysSet =
  (seasons: Contract, seasonId: bigint, treeIds: readonly bigint[], days: readonly number[]): Check =>
  async (ctx) => {
    for (const [i, treeId] of treeIds.entries()) {
      const ts = await treeSeason(ctx, seasons, seasonId, treeId);
      if (!ts.planned || Number(ts.harvestDay) !== days[i]) return false;
    }
    return true;
  };

/** A season transition (e.g. `finalizeSnapshot`): the season is already past `state`. */
export const seasonPast =
  (seasons: Contract, seasonId: bigint, state: keyof typeof SEASON_STATE): Check =>
  async (ctx) => {
    const season = (await ctx.read({ ...seasons, functionName: "getSeason", args: [seasonId] })) as {
      state: number;
    };
    return Number(season.state) > SEASON_STATE[state];
  };

/** `payServiceFees(seasonId, treeIds)` (M11): every tree's service fee is already paid. */
export const feesPaid =
  (seasons: Contract, seasonId: bigint, treeIds: readonly bigint[]): Check =>
  async (ctx) => {
    for (const treeId of treeIds) {
      const paid = await ctx.read({ ...seasons, functionName: "feePaid", args: [seasonId, treeId] });
      if (paid !== true) return false;
    }
    return true;
  };
