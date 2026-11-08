/**
 * M6.4 decision panel helpers (ADR-0007): pure functions, no React.
 *
 * The recommendation (per-day expectations and the optimal split for each lambda of the grid) is
 * precomputed by the backend; the browser only snaps the slider to the grid, explains the split and
 * turns it into whole trees per day with the capacity left right now.
 */

export const LAMBDAS = [0, 0.25, 0.5, 1, 2] as const;
export const LAMBDA_LABELS = ["Riske kayıtsız", "Hafif temkinli", "Dengeli", "Temkinli", "Çok temkinli"];

export type PlanDay = {
  day: number;
  mean: number;
  tail90: number;
  price_b: number;
  survival: number;
  quality: number;
  p_rain: number;
};
export type PlanSplit = { lam: number; days: [number, number][]; mean: number; tail: number };

/** Port of `citrus.plan.allocate.trees_per_day`: whole trees per day, largest remainder, capped by
 * each day's free capacity, ties to the earlier day; always sums to n. */
export function treesPerDay(x: number[], n: number, free: number[]): number[] {
  if (x.length !== free.length) throw new Error("x and free must have one value per day");
  if (free.reduce((a, b) => a + b, 0) < n) throw new Error("not enough free capacity for the trees");
  const want = x.map((v) => Math.max(0, v) * n);
  const counts = want.map((v, i) => Math.min(Math.floor(v + 1e-9), free[i]!));
  let left = n - counts.reduce((a, b) => a + b, 0);
  while (left > 0) {
    let best = -1;
    for (let i = 0; i < x.length; i++) {
      if (counts[i]! >= free[i]!) continue;
      if (best < 0 || counts[i]! - want[i]! < counts[best]! - want[best]!) best = i;
    }
    counts[best]! += 1;
    left -= 1;
  }
  return counts;
}

export type CapacityDay = { day: number; planned: number; capacity: number };
export type MyTree = { tree_id: number; harvest_day: number | null; planned: boolean };
export type Move = { tree: number; from: number | null; to: number };

/** The user's trees spread over the split's days. Their own current slots count as free (they are
 * being re-planned); trees already on their target day get no transaction. */
export function planMoves(split: PlanSplit, capacity: CapacityDay[], mine: MyTree[]): Move[] {
  const own = new Map<number, number>();
  for (const t of mine) {
    if (t.planned && t.harvest_day != null) own.set(t.harvest_day, (own.get(t.harvest_day) ?? 0) + 1);
  }
  const share = new Map(split.days);
  const days = capacity.map((c) => c.day);
  const free = capacity.map((c) => c.capacity - c.planned + (own.get(c.day) ?? 0));
  // A tree that does not fit on a recommended day goes to the free day nearest to one: days off the
  // split get a tiny weight falling with that distance, which only breaks the allocator's ties.
  const recommended = split.days.map(([d]) => d);
  const near = (d: number) => Math.min(...recommended.map((r) => Math.abs(r - d)));
  const counts = treesPerDay(
    days.map((d) => share.get(d) ?? 1e-6 / (1 + near(d))),
    mine.length,
    free,
  );
  // Keep trees already on a chosen day there, then fill the remaining slots in tree order.
  const slots = new Map(days.map((d, i) => [d, counts[i]!]));
  const target = new Map<number, number>();
  const sorted = [...mine].sort((a, b) => a.tree_id - b.tree_id);
  for (const t of sorted) {
    if (t.planned && t.harvest_day != null && (slots.get(t.harvest_day) ?? 0) > 0) {
      target.set(t.tree_id, t.harvest_day);
      slots.set(t.harvest_day, slots.get(t.harvest_day)! - 1);
    }
  }
  for (const t of sorted) {
    if (target.has(t.tree_id)) continue;
    const day = days.find((d) => (slots.get(d) ?? 0) > 0)!;
    target.set(t.tree_id, day);
    slots.set(day, slots.get(day)! - 1);
  }
  const moves = sorted
    .filter((t) => !(t.planned && t.harvest_day === target.get(t.tree_id)))
    .map((t) => ({ tree: t.tree_id, from: t.planned ? t.harvest_day : null, to: target.get(t.tree_id)! }));
  return orderMoves(moves, capacity);
}

/** Transactions run one by one and each must find room on its day: send first the moves whose
 * target has room, freeing the days later moves need. Throws on a cycle it cannot order. */
export function orderMoves(moves: Move[], capacity: CapacityDay[]): Move[] {
  const planned = new Map(capacity.map((c) => [c.day, c.planned]));
  const cap = new Map(capacity.map((c) => [c.day, c.capacity]));
  const left = [...moves];
  const out: Move[] = [];
  while (left.length > 0) {
    const i = left.findIndex((m) => (planned.get(m.to) ?? 0) < (cap.get(m.to) ?? 0));
    if (i < 0) throw new Error("the moves cannot be ordered within the day capacities");
    const [m] = left.splice(i, 1);
    if (m!.from != null) planned.set(m!.from, (planned.get(m!.from) ?? 0) - 1);
    planned.set(m!.to, (planned.get(m!.to) ?? 0) + 1);
    out.push(m!);
  }
  return out;
}

export type Reason = {
  key: "price" | "survival" | "quality" | "rain" | "tail";
  impact: number;
  text: string;
};

const avg = (values: number[], weights: number[]) => {
  const w = weights.reduce((a, b) => a + b, 0);
  return values.reduce((a, v, i) => a + v * weights[i]!, 0) / w;
};
const pctChange = (v: number) => `${v >= 0 ? "+" : "−"}%${Math.abs(100 * v).toFixed(0)}`;
const fmt = (v: number) => v.toLocaleString("tr-TR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

/** The three biggest reasons why the split's days beat the window on average: price, fruit left and
 * quality as log ratios, rain as the change in postponement chance, and for lambda > 0 the gain in
 * the worst-10% mean over the lambda = 0 split. An approximate reading, not an exact decomposition. */
export function explain(days: PlanDay[], split: PlanSplit, neutral?: PlanSplit): Reason[] {
  if (days.length === 0 || split.days.length === 0) return [];
  const byDay = new Map(days.map((d) => [d.day, d]));
  const picked = split.days.filter(([d]) => byDay.has(d));
  const rows = picked.map(([d]) => byDay.get(d)!);
  const w = picked.map(([, x]) => x);
  const ones = days.map(() => 1);
  const pair = (f: (d: PlanDay) => number) => [avg(rows.map(f), w), avg(days.map(f), ones)] as const;
  const [price, priceAll] = pair((d) => d.price_b);
  const [surv, survAll] = pair((d) => d.survival);
  const [qual, qualAll] = pair((d) => d.quality);
  const [rain, rainAll] = pair((d) => d.p_rain);
  const reasons: Reason[] = [
    {
      key: "price",
      impact: Math.log(price / priceAll),
      text: `Fiyat: önerilen günlerde beklenen B fiyatı ${fmt(price)} SIM/kg, pencere ortalaması ${fmt(priceAll)} (${pctChange(price / priceAll - 1)}).`,
    },
    {
      key: "survival",
      impact: Math.log(surv / survAll),
      text: `Ağaçta kalan meyve: önerilen günlerde beklenen %${(100 * surv).toFixed(0)}, pencere ortalaması %${(100 * survAll).toFixed(0)} (don, dökülme, çatlama).`,
    },
    {
      key: "quality",
      impact: Math.log(qual / qualAll),
      text: `Kalite: önerilen günlerde beklenen kalite çarpanı ${qual.toFixed(2)}, pencere ortalaması ${qualAll.toFixed(2)} (olgunluk).`,
    },
    {
      key: "rain",
      impact: rainAll - rain,
      text: `Yağış: ertelenme olasılığı %${(100 * rain).toFixed(0)}, pencere ortalaması %${(100 * rainAll).toFixed(0)}.`,
    },
  ];
  if (split.lam > 0 && neutral && neutral.tail > 0 && split.tail > neutral.tail + 1e-9) {
    reasons.push({
      key: "tail",
      impact: Math.log(split.tail / neutral.tail),
      text: `Kötü yıl koruması: en kötü %10'un ortalaması ${fmt(neutral.tail)} → ${fmt(split.tail)} SIM/kg; bunun için beklenen gelirden ${fmt(Math.max(0, neutral.mean - split.mean))} SIM/kg feda ediliyor.`,
    });
  }
  return reasons
    .filter((r) => Math.abs(r.impact) >= 0.005)
    .sort((a, b) => Math.abs(b.impact) - Math.abs(a.impact))
    .slice(0, 3)
    .map((r) => (r.impact < 0 ? { ...r, text: `${r.text} Bu etken önerinin aleyhine.` } : r));
}

/** Slider position (0..4) of a lambda; the grid is fixed, so this is an exact lookup. */
export const lambdaIndex = (lam: number) =>
  Math.max(
    0,
    LAMBDAS.findIndex((l) => Math.abs(l - lam) < 1e-9),
  );
