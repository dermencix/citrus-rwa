import { describe, expect, it } from "vitest";

import type { Move } from "./plan";
import {
  type ReplanSeason,
  type ReplanTree,
  assignTargets,
  dayLoads,
  orderChunks,
  postponeTargets,
  previewReplan,
  swapTargets,
} from "./replan";

const SEASON: ReplanSeason = {
  state: "Locked",
  window_start_day: 90,
  window_end_day: 120,
  plan_deadline_day: 80,
  daily_capacity: 2,
};
const TODAY = 95;

const tree = (tree_id: number, day: number | null, openReport = false): ReplanTree => ({
  tree_id,
  planned: day !== null,
  harvest_day: day,
  openReport,
});

/** The final plan after the preview's moves (all chunks). */
const finalDays = (trees: ReplanTree[], moves: Move[]) => {
  const days = new Map(trees.map((t) => [t.tree_id, t.harvest_day]));
  for (const m of moves) days.set(m.tree, m.to);
  return days;
};

describe("previewReplan", () => {
  it("postpones day X to day Y within capacity, in one call", () => {
    const trees = [tree(1, 100), tree(2, 100), tree(3, 101)];
    const p = previewReplan(SEASON, trees, postponeTargets(trees, 2, 100, 102), TODAY, true);
    expect(p.blocked).toBeUndefined();
    expect(p.moves).toEqual([
      { tree: 1, from: 100, to: 102 },
      { tree: 2, from: 100, to: 102 },
    ]);
    expect(p.chunks).toEqual([p.moves]);
    expect(p.loads).toEqual([
      { day: 100, before: 2, after: 0, capacity: 2, over: false },
      { day: 102, before: 0, after: 2, capacity: 2, over: false },
    ]);
  });

  it("spreads a day over a range using only the room each day has", () => {
    const trees = [tree(1, 100), tree(2, 100), tree(3, 101), tree(4, 102), tree(5, 102)];
    // Day 101 has one free slot, 102 none, 103 two.
    const targets = postponeTargets(trees, 2, 100, 101, 103);
    expect(targets).toEqual([
      { tree: 1, to: 101 },
      { tree: 2, to: 103 },
    ]);
    const p = previewReplan(SEASON, trees, targets, TODAY, true);
    expect(p.blocked).toBeUndefined();
    expect(p.loads.find((l) => l.day === 101)).toMatchObject({ after: 2, over: false });
  });

  it("says when a spread runs out of room", () => {
    const trees = [tree(1, 100), tree(2, 100), tree(3, 101), tree(4, 101)];
    const p = previewReplan(SEASON, trees, postponeTargets(trees, 2, 100, 101), TODAY, true);
    expect(p.checks.map((c) => c.reason)).toEqual([
      "Hedef günlerde yer kalmadı",
      "Hedef günlerde yer kalmadı",
    ]);
    expect(p.blocked).toBe("Taşınacak ağaç yok");
  });

  it("swaps two full days at capacity 1 in one call", () => {
    const season = { ...SEASON, daily_capacity: 1 };
    const trees = [tree(1, 100), tree(2, 101)];
    const p = previewReplan(season, trees, swapTargets(trees, 100, 101), TODAY, true);
    expect(p.blocked).toBeUndefined();
    expect(p.chunks).toEqual([
      [
        { tree: 1, from: 100, to: 101 },
        { tree: 2, from: 101, to: 100 },
      ],
    ]);
    expect(p.loads.every((l) => l.after === 1 && !l.over)).toBe(true);
  });

  it("leaves out a tree with an open report, with its reason", () => {
    const trees = [tree(1, 100), tree(2, 100, true)];
    const p = previewReplan(SEASON, trees, postponeTargets(trees, 2, 100, 102), TODAY, true);
    expect(p.checks).toEqual([
      { tree: 1, from: 100, to: 102, reason: undefined },
      { tree: 2, from: 100, to: 102, reason: "Bekleyen ya da onaylı raporu var: günü değiştirilemez" },
    ]);
    expect(p.moves.map((m) => m.tree)).toEqual([1]);
    expect(p.loads.find((l) => l.day === 100)?.after).toBe(1); // the reported tree stays
  });

  it("rejects a past day, a day outside the window and a tree not in the season", () => {
    const trees = [tree(1, 100), tree(2, 100)];
    const p = previewReplan(
      SEASON,
      trees,
      [...assignTargets([1], 94), ...assignTargets([2], 121), ...assignTargets([9], 100)],
      TODAY,
      true,
    );
    expect(p.checks.map((c) => c.reason)).toEqual([
      "Gün 94 geçmiş (bugün 95)",
      "Gün 121 hasat penceresinin (90–120) dışında",
      "Ağaç bu sezonda değil",
    ]);
    expect(p.moves).toEqual([]);
    expect(p.chunks).toBeNull();
  });

  it("blocks signing when the final plan is over capacity", () => {
    const trees = [tree(1, 100), tree(2, 101), tree(3, 101)];
    const p = previewReplan(SEASON, trees, assignTargets([1], 101), TODAY, true);
    expect(p.loads.find((l) => l.day === 101)).toMatchObject({ after: 3, over: true });
    expect(p.blocked).toBe("Kapasite aşılıyor: gün 101 (3/2)");
    expect(p.chunks).toBeNull();
  });

  it("follows the season rules: deadline, state and producer", () => {
    const trees = [tree(1, 100)];
    const targets = assignTargets([1], 102);
    expect(previewReplan(SEASON, trees, targets, 80, true).blocked).toMatch(/gün seçme süresi/);
    expect(previewReplan({ ...SEASON, state: "Finalized" }, trees, targets, TODAY, true).blocked).toMatch(
      /Locked/,
    );
    expect(previewReplan(SEASON, trees, targets, TODAY, false).blocked).toMatch(/üreticisi değilsiniz/);
  });

  it("does not move a tree onto the day it already has", () => {
    const trees = [tree(1, 100)];
    const p = previewReplan(SEASON, trees, assignTargets([1], 100), TODAY, true);
    expect(p.moves).toEqual([]);
    expect(p.blocked).toBe("Taşınacak ağaç yok");
  });
});

describe("orderChunks (more than MAX_BATCH trees)", () => {
  /** Replays chunks like the contract: each call's final plan must fit on its receiving days. */
  function replay(trees: ReplanTree[], chunks: Move[][], capacity: number) {
    let load = dayLoads(trees);
    for (const chunk of chunks) {
      expect(chunk.length).toBeLessThanOrEqual(50);
      expect(chunk.map((m) => m.tree)).toEqual([...chunk.map((m) => m.tree)].sort((a, b) => a - b));
      const next = new Map(load);
      for (const m of chunk) if (m.from !== null) next.set(m.from, next.get(m.from)! - 1);
      for (const m of chunk) next.set(m.to, (next.get(m.to) ?? 0) + 1);
      for (const m of chunk) expect(next.get(m.to)!).toBeLessThanOrEqual(capacity);
      load = next;
    }
    return load;
  }

  it("postponing 60 trees to an empty day goes in two valid calls", () => {
    const trees = Array.from({ length: 60 }, (_, i) => tree(i + 1, 100));
    const season = { ...SEASON, daily_capacity: 60 };
    const p = previewReplan(season, trees, postponeTargets(trees, 60, 100, 101), TODAY, true);
    expect(p.blocked).toBeUndefined();
    expect(p.chunks?.map((c) => c.length)).toEqual([50, 10]);
    const load = replay(trees, p.chunks!, 60);
    expect(load.get(101)).toBe(60);
  });

  it("a 60 + 60 swap between full days is split into pairs that keep every call valid", () => {
    const trees = [
      ...Array.from({ length: 60 }, (_, i) => tree(i + 1, 100)),
      ...Array.from({ length: 60 }, (_, i) => tree(i + 101, 101)),
    ];
    const season = { ...SEASON, daily_capacity: 60 };
    const p = previewReplan(season, trees, swapTargets(trees, 100, 101), TODAY, true);
    expect(p.blocked).toBeUndefined();
    expect(p.chunks!.length).toBeGreaterThan(2);
    replay(trees, p.chunks!, 60);
    const final = finalDays(trees, p.chunks!.flat());
    expect(final.get(1)).toBe(101);
    expect(final.get(101)).toBe(100);
  });

  it("refuses when no order keeps every call valid (a three-day rotation of full days)", () => {
    // 3 full days rotated in a cycle: any valid call needs trees from all three days at once,
    // which the pairing does not build; with 3 x 20 trees the move set exceeds one call.
    const trees = [100, 101, 102].flatMap((day, d) =>
      Array.from({ length: 20 }, (_, i) => tree(d * 100 + i + 1, day)),
    );
    const capacity = 20;
    const moves: Move[] = trees.map((t) => ({
      tree: t.tree_id,
      from: t.harvest_day,
      to: t.harvest_day === 102 ? 100 : t.harvest_day! + 1,
    }));
    expect(orderChunks(dayLoads(trees), moves, capacity)).toBeNull();
    const p = previewReplan(
      { ...SEASON, daily_capacity: capacity },
      trees,
      moves.map((m) => ({ tree: m.tree, to: m.to })),
      TODAY,
      true,
    );
    expect(p.blocked).toMatch(/daha küçük gruplar halinde/);
    expect(p.chunks).toBeNull();
  });
});
