import { describe, expect, it } from "vitest";

import { chunks, explain, lambdaIndex, planMoves, treesPerDay, type PlanDay } from "./plan";

describe("treesPerDay (same vectors as backend tests/plan/test_cvar.py)", () => {
  it("matches the Python allocator", () => {
    expect(treesPerDay([0.5, 0.5], 3, [3, 3])).toEqual([2, 1]);
    expect(treesPerDay([1, 0, 0], 4, [2, 1, 5])).toEqual([2, 1, 1]);
    expect(treesPerDay([0.2, 0.3, 0.5], 10, [9, 9, 9])).toEqual([2, 3, 5]);
    expect(treesPerDay([0, 0], 0, [0, 0])).toEqual([0, 0]);
    expect(() => treesPerDay([1], 3, [2])).toThrow();
  });

  it("always sums to n within capacity", () => {
    let seed = 7;
    const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let k = 0; k < 200; k++) {
      const m = 1 + Math.floor(rand() * 7);
      const free = Array.from({ length: m }, () => Math.floor(rand() * 4));
      const total = free.reduce((a, b) => a + b, 0);
      const n = Math.floor(rand() * (total + 1));
      const raw = free.map(() => rand());
      const s = raw.reduce((a, b) => a + b, 0);
      const counts = treesPerDay(
        raw.map((v) => v / s),
        n,
        free,
      );
      expect(counts.reduce((a, b) => a + b, 0)).toBe(n);
      counts.forEach((c, i) => expect(c).toBeLessThanOrEqual(free[i]!));
    }
  });
});

describe("planMoves", () => {
  const capacity = [
    { day: 10, planned: 1, capacity: 1 },
    { day: 11, planned: 0, capacity: 1 },
    { day: 12, planned: 1, capacity: 2 },
  ];

  it("re-plans the user's trees, freeing their own slots and skipping trees already in place", () => {
    const mine = [
      { tree_id: 5, harvest_day: 10, planned: true },
      { tree_id: 3, harvest_day: null, planned: false },
    ];
    const moves = planMoves(
      {
        lam: 1,
        days: [
          [11, 0.5],
          [12, 0.5],
        ],
        mean: 1,
        tail: 1,
      },
      capacity,
      mine,
    );
    // tree 3 goes first (tree order) and day 11 is free; tree 5 leaves day 10 for day 12
    expect(moves).toEqual([
      { tree: 3, from: null, to: 11 },
      { tree: 5, from: 10, to: 12 },
    ]);
  });

  it("keeps a tree that already sits on a recommended day", () => {
    const mine = [{ tree_id: 5, harvest_day: 10, planned: true }];
    expect(planMoves({ lam: 0, days: [[10, 1]], mean: 1, tail: 1 }, capacity, mine)).toEqual([]);
  });

  it("returns moves in ascending tree order for one batch call", () => {
    const cap = [
      { day: 1, planned: 1, capacity: 1 },
      { day: 2, planned: 0, capacity: 1 },
    ];
    // tree 9 sits on day 1; the split wants day 2 first, so the unplanned tree 2 takes day 2 and 9
    // stays: whatever the plan, the moves come sorted and need no ordering any more
    const moves = planMoves({ lam: 0, days: [[2, 1]], mean: 1, tail: 1 }, cap, [
      { tree_id: 9, harvest_day: 1, planned: true },
      { tree_id: 2, harvest_day: null, planned: false },
    ]);
    expect(moves.map((m) => m.tree)).toEqual([...moves.map((m) => m.tree)].sort((a, b) => a - b));
  });

  it("splits batches at MAX_BATCH", () => {
    const ids = Array.from({ length: 120 }, (_, i) => i + 1);
    expect(chunks(ids).map((c) => c.length)).toEqual([50, 50, 20]);
    expect(chunks([])).toEqual([]);
  });
});

describe("explain", () => {
  const day = (d: number, price_b: number, survival = 1, quality = 1, p_rain = 0): PlanDay => ({
    day: d,
    mean: price_b * survival * quality,
    tail90: price_b * survival * quality * 0.8,
    price_b,
    survival,
    quality,
    p_rain,
  });

  it("ranks the biggest reasons first", () => {
    const days = [day(1, 20, 1), day(2, 22, 0.95), day(3, 30, 0.9)];
    const reasons = explain(days, { lam: 0, days: [[3, 1]], mean: 27, tail: 20 });
    expect(reasons[0]!.key).toBe("price");
    expect(reasons[1]!.key).toBe("survival");
    expect(reasons.length).toBeLessThanOrEqual(3);
  });

  it("adds the worst-year protection for a cautious split", () => {
    const days = [day(1, 20), day(2, 21)];
    const neutral = { lam: 0, days: [[2, 1]] as [number, number][], mean: 21, tail: 10 };
    const reasons = explain(
      days,
      {
        lam: 1,
        days: [
          [1, 0.5],
          [2, 0.5],
        ],
        mean: 20.5,
        tail: 15,
      },
      neutral,
    );
    expect(reasons[0]!.key).toBe("tail");
    expect(reasons[0]!.text).toContain("10,0 → 15,0");
  });

  it("maps lambdas to slider steps", () => {
    expect(lambdaIndex(0)).toBe(0);
    expect(lambdaIndex(0.5)).toBe(2);
    expect(lambdaIndex(2)).toBe(4);
  });
});

describe("overflow", () => {
  it("sends a tree that does not fit to the free day nearest to the recommended one", () => {
    const capacity = [1, 2, 3, 4, 5].map((day) => ({ day, planned: day === 4 ? 1 : 0, capacity: 2 }));
    const mine = [1, 2, 3].map((tree_id) => ({ tree_id, harvest_day: null, planned: false }));
    const moves = planMoves({ lam: 0, days: [[4, 1]], mean: 1, tail: 1 }, capacity, mine);
    // day 4 has one slot left; days 3 and 5 are one day away, day 1 is three
    expect(moves.map((m) => m.to).sort()).toEqual([3, 4, 5]);
  });
});
