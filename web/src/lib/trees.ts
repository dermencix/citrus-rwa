/** Which trees the season contract sees. `/trees` also lists registry trees that are not minted
 *  yet (metadata only, no owner); the contract counts and snapshots only minted ones. */
import type { S } from "./api";

type TreeLike = Pick<S["TreeOut"], "tree_id" | "owner" | "crop">;

/** Minted trees of a crop (an owner on chain), as the contract's `treeCountByCrop` counts them.
 *  Both the capacity check and the snapshot list use this, so they cannot disagree. */
export function onChainTreesOfCrop<T extends TreeLike>(trees: readonly T[], cropId: number): T[] {
  return trees.filter((t) => t.owner != null && t.crop?.crop_id === cropId);
}

/**
 * Trees still to snapshot for a season, in ascending id order. Null while either list is still
 * loading (or failed): the snapshot action must not be sent with a partial list.
 */
export function snapshotCandidates(
  trees: readonly TreeLike[] | undefined,
  recordedTreeIds: readonly number[] | undefined,
  cropId: number,
): number[] | null {
  if (trees === undefined || recordedTreeIds === undefined) return null;
  const done = new Set(recordedTreeIds);
  return onChainTreesOfCrop(trees, cropId)
    .map((t) => t.tree_id)
    .filter((id) => !done.has(id))
    .sort((a, b) => a - b);
}
