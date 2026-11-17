/**
 * Producer bulk replanning (`producerSetHarvestDays`, ADR-0011), checked in the browser with the
 * contract's own rules so the preview says what the chain will accept:
 *
 * - the season is Locked or Harvesting, the plan deadline has passed, the caller is its producer;
 * - every new day is today or later (`DayInPast`) and inside the window (`DayOutsideWindow`);
 * - every tree is in the season (`TreeNotInSeason`) and has no pending/approved report
 *   (`ReportAlreadyOpen`);
 * - ids strictly ascending, at most MAX_BATCH per call;
 * - capacity is checked on the batch's final plan: all its trees leave their day first, then each
 *   is placed (`DayAtCapacity`), so swaps work inside one call.
 *
 * A move set larger than MAX_BATCH is split; each chunk is checked on its own final state, so the
 * chunks are ordered (and paired) to keep every intermediate plan within capacity, or refused.
 */
import { MAX_BATCH, type Move } from "./plan";

export type ReplanSeason = {
  state: string;
  window_start_day: number;
  window_end_day: number;
  plan_deadline_day: number;
  daily_capacity: number;
};

export type ReplanTree = {
  tree_id: number;
  planned: boolean;
  harvest_day: number | null;
  /** The latest report is Pending or Approved (a rejected one does not block). */
  openReport: boolean;
};

/** A requested move; `to: null` means no room was found for it (spread ran out of capacity). */
export type Target = { tree: number; to: number | null };

export type TreeCheck = { tree: number; from: number | null; to: number | null; reason?: string };

export type DayLoad = { day: number; before: number; after: number; capacity: number; over: boolean };

export type ReplanPreview = {
  /** Every requested tree, eligible (no reason) or not (Turkish reason). */
  checks: TreeCheck[];
  /** Eligible changes, ascending tree id (trees already on their target day are left out). */
  moves: Move[];
  /** Days whose load changes, with the final load; `over` when it breaks the capacity. */
  loads: DayLoad[];
  /** Why nothing can be sent (season rule, over capacity, unsplittable), or undefined. */
  blocked?: string;
  /** The transactions, in order; null when blocked. */
  chunks: Move[][] | null;
};

/** Why the producer cannot replan this season at all now, or undefined. */
export function seasonBlock(season: ReplanSeason, today: number, isProducer: boolean): string | undefined {
  if (season.state !== "Locked" && season.state !== "Harvesting")
    return "Günler yalnızca sezon kilitliyken (Locked) ya da hasatta değiştirilebilir";
  if (today <= season.plan_deadline_day)
    return `Hak sahiplerinin gün seçme süresi (gün ${season.plan_deadline_day}) bitmeden üretici gün değiştiremez`;
  if (!isProducer)
    return "Bu sezonun üreticisi değilsiniz: günleri yalnızca sezonun üreticisi değiştirebilir";
  return undefined;
}

/** Why this single move is refused by the contract, or undefined. */
export function moveBlock(
  season: ReplanSeason,
  today: number,
  tree: ReplanTree | undefined,
  to: number | null,
): string | undefined {
  if (!tree) return "Ağaç bu sezonda değil";
  if (tree.openReport) return "Bekleyen ya da onaylı raporu var: günü değiştirilemez";
  if (to === null) return "Hedef günlerde yer kalmadı";
  if (to < today) return `Gün ${to} geçmiş (bugün ${today})`;
  if (to < season.window_start_day || to > season.window_end_day)
    return `Gün ${to} hasat penceresinin (${season.window_start_day}–${season.window_end_day}) dışında`;
  return undefined;
}

/** Planned trees per day. */
export function dayLoads(trees: readonly ReplanTree[]): Map<number, number> {
  const load = new Map<number, number>();
  for (const t of trees) {
    if (t.planned && t.harvest_day != null) load.set(t.harvest_day, (load.get(t.harvest_day) ?? 0) + 1);
  }
  return load;
}

/** Loads after `moves`, starting from `load` (not modified). */
function applyMoves(load: ReadonlyMap<number, number>, moves: readonly Move[]): Map<number, number> {
  const next = new Map(load);
  for (const m of moves) if (m.from !== null) next.set(m.from, (next.get(m.from) ?? 0) - 1);
  for (const m of moves) next.set(m.to, (next.get(m.to) ?? 0) + 1);
  return next;
}

/** The contract's check for one call: every receiving day fits on the call's final plan. */
function chunkFits(load: ReadonlyMap<number, number>, moves: readonly Move[], capacity: number): boolean {
  const next = applyMoves(load, moves);
  return moves.every((m) => (next.get(m.to) ?? 0) <= capacity);
}

/**
 * Orders `moves` into calls of at most `size` trees, each valid on the plan the earlier calls left.
 * Greedy: add moves that fit; a move that only fits together with another one (a swap between full
 * days) is added with that partner. Null when no such order is found.
 */
export function orderChunks(
  load: ReadonlyMap<number, number>,
  moves: readonly Move[],
  capacity: number,
  size = MAX_BATCH,
): Move[][] | null {
  const sorted = [...moves].sort((a, b) => a.tree - b.tree);
  if (sorted.length <= size) return chunkFits(load, sorted, capacity) ? [sorted] : null;
  let current = new Map(load);
  let pending = sorted;
  const out: Move[][] = [];
  while (pending.length > 0) {
    const chunk: Move[] = [];
    let progress = true;
    while (progress && chunk.length < size) {
      progress = false;
      for (const m of pending) {
        if (chunk.includes(m)) continue;
        if (chunk.length < size && chunkFits(current, [...chunk, m], capacity)) {
          chunk.push(m);
          progress = true;
          continue;
        }
        if (chunk.length + 2 > size) continue;
        // A partner leaving m's target day (towards a day that then fits too).
        const partner = pending.find(
          (p) =>
            p !== m &&
            !chunk.includes(p) &&
            p.from === m.to &&
            chunkFits(current, [...chunk, m, p], capacity),
        );
        if (partner) {
          chunk.push(m, partner);
          progress = true;
        }
      }
    }
    if (chunk.length === 0) return null;
    chunk.sort((a, b) => a.tree - b.tree);
    out.push(chunk);
    current = applyMoves(current, chunk);
    pending = pending.filter((m) => !chunk.includes(m));
  }
  return out;
}

/** Checks the requested targets and builds the preview (pure: the UI renders it as is). */
export function previewReplan(
  season: ReplanSeason,
  trees: readonly ReplanTree[],
  targets: readonly Target[],
  today: number,
  isProducer: boolean,
): ReplanPreview {
  const byId = new Map(trees.map((t) => [t.tree_id, t]));
  const seen = new Set<number>();
  const checks: TreeCheck[] = [];
  for (const target of [...targets].sort((a, b) => a.tree - b.tree)) {
    if (seen.has(target.tree)) continue; // the last word per tree wins in the UI; ids are unique here
    seen.add(target.tree);
    const tree = byId.get(target.tree);
    const from = tree?.planned ? tree.harvest_day : null;
    checks.push({
      tree: target.tree,
      from,
      to: target.to,
      reason: moveBlock(season, today, tree, target.to),
    });
  }
  const moves: Move[] = checks
    .filter((c) => c.reason === undefined && c.to !== null && c.to !== c.from)
    .map((c) => ({ tree: c.tree, from: c.from, to: c.to! }));

  const before = dayLoads(trees);
  const after = applyMoves(before, moves);
  const touched = new Set<number>();
  for (const m of moves) {
    if (m.from !== null) touched.add(m.from);
    touched.add(m.to);
  }
  const receiving = new Set(moves.map((m) => m.to));
  const loads: DayLoad[] = [...touched]
    .sort((a, b) => a - b)
    .map((day) => {
      const final = after.get(day) ?? 0;
      return {
        day,
        before: before.get(day) ?? 0,
        after: final,
        capacity: season.daily_capacity,
        over: receiving.has(day) && final > season.daily_capacity,
      };
    });

  let blocked = seasonBlock(season, today, isProducer);
  if (!blocked && moves.length === 0) blocked = "Taşınacak ağaç yok";
  const over = loads.filter((l) => l.over);
  if (!blocked && over.length > 0) {
    blocked = `Kapasite aşılıyor: ${over.map((l) => `gün ${l.day} (${l.after}/${l.capacity})`).join(", ")}`;
  }
  let chunks: Move[][] | null = null;
  if (!blocked) {
    chunks = orderChunks(before, moves, season.daily_capacity);
    if (!chunks) {
      blocked = `${moves.length} ağaç, her ara adımda kapasite korunacak şekilde ${MAX_BATCH}'lik işlemlere bölünemedi; değişikliği daha küçük gruplar halinde yapın`;
    }
  }
  return { checks, moves, loads, blocked, chunks: blocked ? null : chunks };
}

// --- target builders -------------------------------------------------------------------------

/** Trees planned on `day`, ascending id. */
export const treesOnDay = (trees: readonly ReplanTree[], day: number) =>
  trees.filter((t) => t.planned && t.harvest_day === day).sort((a, b) => a.tree_id - b.tree_id);

/**
 * Postpones every tree of day `from` to `toStart`, or spreads them over `toStart..toEnd` in day
 * order, using only the room each day has (the trees leaving `from` free their own slots). Trees
 * that do not fit get `to: null` (shown as "no room"); trees with an open report keep their
 * target so the preview can say why they stay.
 */
export function postponeTargets(
  trees: readonly ReplanTree[],
  capacity: number,
  from: number,
  toStart: number,
  toEnd = toStart,
): Target[] {
  const moving = treesOnDay(trees, from);
  const load = dayLoads(trees);
  const movable = moving.filter((t) => !t.openReport);
  load.set(from, (load.get(from) ?? 0) - movable.length);
  const days: number[] = [];
  for (let d = Math.min(toStart, toEnd); d <= Math.max(toStart, toEnd); d++) days.push(d);
  const targets: Target[] = [];
  let i = 0;
  for (const t of moving) {
    if (t.openReport) {
      targets.push({ tree: t.tree_id, to: toStart });
      continue;
    }
    while (i < days.length && (load.get(days[i]!) ?? 0) >= capacity) i++;
    const day = days[i];
    if (day === undefined) {
      targets.push({ tree: t.tree_id, to: null });
      continue;
    }
    load.set(day, (load.get(day) ?? 0) + 1);
    targets.push({ tree: t.tree_id, to: day });
  }
  return targets;
}

/** The chosen trees, all to `day`. */
export const assignTargets = (treeIds: readonly number[], day: number): Target[] =>
  treeIds.map((tree) => ({ tree, to: day }));

/** Every tree of day `a` to `b` and of `b` to `a`. */
export const swapTargets = (trees: readonly ReplanTree[], a: number, b: number): Target[] => [
  ...treesOnDay(trees, a).map((t) => ({ tree: t.tree_id, to: b })),
  ...treesOnDay(trees, b).map((t) => ({ tree: t.tree_id, to: a })),
];
