import { describe, expect, it } from "vitest";

import { onChainTreesOfCrop, snapshotCandidates } from "./trees";

const VALENCIA = { crop_id: 1, name: "Valencia" } as never;
const WASHINGTON = { crop_id: 2, name: "Washington" } as never;
const OWNER = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8";

const tree = (tree_id: number, crop: unknown, owner: string | null) => ({
  tree_id,
  crop: crop as never,
  owner,
});

// One crop with a minted tree and a registry-only one (metadata, not minted: no owner).
const TREES = [
  tree(3, VALENCIA, OWNER),
  tree(1, VALENCIA, OWNER),
  tree(2, VALENCIA, null),
  tree(4, WASHINGTON, OWNER),
  tree(5, null, null),
];

describe("onChainTreesOfCrop", () => {
  it("keeps only minted trees of the crop", () => {
    expect(onChainTreesOfCrop(TREES, 1).map((t) => t.tree_id)).toEqual([3, 1]);
    expect(onChainTreesOfCrop(TREES, 2).map((t) => t.tree_id)).toEqual([4]);
    expect(onChainTreesOfCrop(TREES, 9)).toEqual([]);
  });
});

describe("snapshotCandidates", () => {
  it("never offers a registry tree that is not minted, and agrees with the capacity count", () => {
    const candidates = snapshotCandidates(TREES, [], 1);
    expect(candidates).toEqual([1, 3]);
    expect(candidates).not.toContain(2);
    // The season form's capacity check counts the same trees the snapshot records.
    expect(candidates?.length).toBe(onChainTreesOfCrop(TREES, 1).length);
  });

  it("leaves out trees already recorded", () => {
    expect(snapshotCandidates(TREES, [1], 1)).toEqual([3]);
    expect(snapshotCandidates(TREES, [1, 3], 1)).toEqual([]);
  });

  it("is null (action disabled) while either list is loading", () => {
    expect(snapshotCandidates(undefined, [], 1)).toBeNull();
    expect(snapshotCandidates(TREES, undefined, 1)).toBeNull();
    expect(snapshotCandidates(undefined, undefined, 1)).toBeNull();
  });
});
