/**
 * "Yapılacak işler": what the connected account should act on now, built from data the pages
 * already read. Pure: the panel and the header badge render its result as is. Roles only decide
 * what is offered (convenience); the contracts and the API decide what is allowed.
 */
import type { S } from "./api";
import { splitClaimables } from "./claims";
import type { RoleName } from "./roles";
import { formatKg, formatSim } from "./units";

/** "Soon" for products and listings: this many days before the last day, the expiry day included. */
export const EXPIRY_WARNING_DAYS = 7;

export type TodoKind =
  | "plan-beneficiary"
  | "pay-fee"
  | "plan-producer"
  | "reports-auditor"
  | "reports-producer"
  | "claim"
  | "lot-expiring"
  | "listing-expiring";

export type TodoItem = {
  id: string;
  kind: TodoKind;
  title: string;
  /** Count or amount, short. */
  detail: string;
  /** Last day to act (SimClock day), or null when there is none. */
  deadlineDay: number | null;
  /** Days left until `deadlineDay` (0 = today is the last day). */
  daysLeft: number | null;
  /** Page where the action happens. */
  href: string;
  /** False: information only (e.g. the producer cannot approve their own season's reports). */
  action: boolean;
};

export type TodoInput = {
  account: string;
  today: number;
  roles: ReadonlySet<RoleName>;
  seasons: readonly Pick<
    S["SeasonOut"],
    | "season_id"
    | "label"
    | "state"
    | "plan_deadline_day"
    | "window_start_day"
    | "producer"
    | "tree_count"
    | "planned"
  >[];
  portfolio: Pick<S["PortfolioOut"], "lots" | "claimables" | "beneficiary_of" | "listings">;
  /** Lot expiry by id (from `/lots`). */
  lotExpiry: ReadonlyMap<number, number>;
  /** `Pending` reports the account could approve (auditors) / of the account's seasons (producers). */
  pendingReports: readonly Pick<S["ReportOut"], "report_id" | "season_id" | "submitter">[];
  pendingProducerReports: readonly Pick<S["ReportOut"], "report_id" | "season_id">[];
};

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/** "3 gün kaldı", "son gün bugün". */
export function daysLeftText(daysLeft: number | null): string {
  if (daysLeft === null) return "";
  if (daysLeft <= 0) return "son gün bugün";
  return `${daysLeft} gün kaldı`;
}

const item = (
  base: Omit<TodoItem, "daysLeft" | "action"> & { action?: boolean },
  today: number,
): TodoItem => ({
  ...base,
  action: base.action ?? true,
  daysLeft: base.deadlineDay === null ? null : base.deadlineDay - today,
});

export function buildTodos(input: TodoInput): TodoItem[] {
  const { account, today, roles, seasons, portfolio, lotExpiry } = input;
  const items: TodoItem[] = [];
  const seasonById = new Map(seasons.map((s) => [s.season_id, s]));

  // 1. Beneficiary: my trees without a day while I may still choose (until the plan deadline).
  const unplannedBySeason = new Map<number, number>();
  for (const ts of portfolio.beneficiary_of) {
    const season = seasonById.get(ts.season_id);
    if (!season || season.state !== "Locked" || today > season.plan_deadline_day || ts.planned) continue;
    unplannedBySeason.set(ts.season_id, (unplannedBySeason.get(ts.season_id) ?? 0) + 1);
  }
  for (const [seasonId, count] of unplannedBySeason) {
    const season = seasonById.get(seasonId)!;
    items.push(
      item(
        {
          id: `plan-beneficiary:${seasonId}`,
          kind: "plan-beneficiary",
          title: `Hasat günü seçin · ${season.label}`,
          detail: `${count} ağacınızın günü yok`,
          deadlineDay: season.plan_deadline_day,
          href: `/seasons/${seasonId}`,
        },
        today,
      ),
    );
  }

  // 1b. Beneficiary (M11, ADR-0013): service fees still due while they can be paid (Locked, until the
  // plan deadline). An unpaid tree's share goes to the producer when its report is approved.
  const feesBySeason = new Map<number, { trees: number; wei: bigint }>();
  for (const ts of portfolio.beneficiary_of) {
    const season = seasonById.get(ts.season_id);
    const due = BigInt(ts.fee_due_wei);
    if (!season || due === 0n || season.state !== "Locked" || today > season.plan_deadline_day) continue;
    const sum = feesBySeason.get(ts.season_id) ?? { trees: 0, wei: 0n };
    feesBySeason.set(ts.season_id, { trees: sum.trees + 1, wei: sum.wei + due });
  }
  for (const [seasonId, { trees, wei }] of feesBySeason) {
    const season = seasonById.get(seasonId)!;
    items.push(
      item(
        {
          id: `pay-fee:${seasonId}`,
          kind: "pay-fee",
          title: `Hizmet bedelini ödeyin · ${season.label}`,
          detail: `${trees} ağaç · ${formatSim(wei)}`,
          deadlineDay: season.plan_deadline_day,
          href: `/seasons/${seasonId}`,
        },
        today,
      ),
    );
  }

  // 2. Producer: after the deadline, my seasons' trees still without a day (harvest cannot start).
  if (roles.has("PRODUCER_ROLE")) {
    for (const season of seasons) {
      if (!same(season.producer, account) || season.state !== "Locked" || today <= season.plan_deadline_day)
        continue;
      const missing = season.tree_count - season.planned;
      if (missing <= 0) continue;
      items.push(
        item(
          {
            id: `plan-producer:${season.season_id}`,
            kind: "plan-producer",
            title: `Varsayılan gün atayın · ${season.label}`,
            detail: `${missing} ağacın günü yok`,
            deadlineDay: season.window_start_day,
            href: "/producer",
          },
          today,
        ),
      );
    }
  }

  // 3. Reports awaiting approval: auditors act (not on their own reports), producers are informed.
  if (roles.has("AUDITOR_ROLE")) {
    const open = input.pendingReports.filter((r) => !same(r.submitter, account));
    if (open.length > 0) {
      items.push(
        item(
          {
            id: "reports-auditor",
            kind: "reports-auditor",
            title: "Onay bekleyen raporlar",
            detail: `${open.length} rapor`,
            deadlineDay: null,
            href: "/auditor",
          },
          today,
        ),
      );
    }
  }
  if (roles.has("PRODUCER_ROLE") && input.pendingProducerReports.length > 0) {
    items.push(
      item(
        {
          id: "reports-producer",
          kind: "reports-producer",
          title: "Raporlarınız denetçi onayı bekliyor",
          detail: `${input.pendingProducerReports.length} rapor`,
          deadlineDay: null,
          href: "/producer",
          action: false,
        },
        today,
      ),
    );
  }

  // 4. Claimable shares: active lots only (lib/claims.ts, the contract's rule).
  const claims = splitClaimables(portfolio.claimables, (lotId) => lotExpiry.get(lotId), today);
  if (claims.claimable.length > 0) {
    const nearest = Math.min(...claims.claimable.map((c) => lotExpiry.get(c.lot_id)!));
    items.push(
      item(
        {
          id: "claim",
          kind: "claim",
          title: "Talep edilebilir ürün",
          detail: `${formatKg(claims.claimableGrams)} · ${claims.claimable.length} parti`,
          deadlineDay: nearest,
          href: "/#talep",
        },
        today,
      ),
    );
  }

  // 5. Products I hold that expire soon (still sellable today).
  for (const lot of portfolio.lots) {
    const expiry = lotExpiry.get(lot.lot_id);
    if (lot.balance <= 0 || expiry === undefined) continue;
    const left = expiry - today;
    if (left < 0 || left > EXPIRY_WARNING_DAYS) continue;
    items.push(
      item(
        {
          id: `lot-expiring:${lot.lot_id}`,
          kind: "lot-expiring",
          title: `Parti #${lot.lot_id} raf ömrünün sonunda`,
          detail: `${formatKg(lot.balance)} elinizde`,
          deadlineDay: expiry,
          href: `/lots/${lot.lot_id}`,
        },
        today,
      ),
    );
  }

  // 6. My open listings that stop being buyable soon.
  for (const listing of portfolio.listings) {
    const last = listing.valid_until_day;
    if (!same(listing.seller, account) || last == null) continue;
    if (listing.status !== "buyable" && listing.status !== "stale") continue;
    const left = last - today;
    if (left < 0 || left > EXPIRY_WARNING_DAYS) continue;
    items.push(
      item(
        {
          id: `listing-expiring:${listing.listing_id}`,
          kind: "listing-expiring",
          title: `İlan #${listing.listing_id} süresi doluyor`,
          detail:
            listing.asset_type === "Tree" ? "Ağaç ilanı" : `${formatKg(listing.fillable_amount)} satışta`,
          deadlineDay: last,
          href: listing.asset_type === "Tree" ? `/trees/${listing.token_id}` : `/lots/${listing.token_id}`,
        },
        today,
      ),
    );
  }

  // Nearest deadline first; items without one after them; information last.
  return items.sort(
    (a, b) =>
      Number(b.action) - Number(a.action) ||
      (a.daysLeft ?? Number.POSITIVE_INFINITY) - (b.daysLeft ?? Number.POSITIVE_INFINITY) ||
      a.id.localeCompare(b.id),
  );
}

/** What the header badge counts. */
export const actionCount = (items: readonly TodoItem[]): number => items.filter((i) => i.action).length;
