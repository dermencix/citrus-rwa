import { describe, expect, it } from "vitest";

import type { RoleName } from "./roles";
import { EXPIRY_WARNING_DAYS, type TodoInput, actionCount, buildTodos, daysLeftText } from "./todo";

const ME = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8";
const OTHER = "0x3c44cdddb6a900fa2b585dd299e03d12fa4293bc";
const TODAY = 50;

const season = (
  id: number,
  extra: Partial<TodoInput["seasons"][number]> = {},
): TodoInput["seasons"][number] => ({
  season_id: id,
  label: "2026/27",
  state: "Locked",
  plan_deadline_day: 55,
  window_start_day: 61,
  producer: OTHER,
  tree_count: 10,
  planned: 10,
  ...extra,
});

const treeSeason = (seasonId: number, treeId: number, planned: boolean, feeDueWei = "0") => ({
  season_id: seasonId,
  tree_id: treeId,
  beneficiary: ME,
  planned,
  harvest_day: planned ? 70 : null,
  latest_report_id: null,
  fee_wei: feeDueWei,
  fee_due_wei: feeDueWei,
  fee_paid: false,
  fee_payer: null,
  forfeited_grams: null,
});

const listing = (id: number, validUntil: number | null, status = "buyable") => ({
  listing_id: id,
  seller: ME,
  asset_type: "Harvest",
  token_id: 3,
  remaining: 30_000,
  price_per_unit: "25",
  active: true,
  alive: status !== "dead",
  status: status as "buyable",
  valid_until_day: validUntil,
  fillable_amount: 30_000,
});

function input(extra: Partial<TodoInput> = {}, roles: RoleName[] = []): TodoInput {
  return {
    account: ME,
    today: TODAY,
    roles: new Set(roles),
    seasons: [],
    portfolio: { lots: [], claimables: [], beneficiary_of: [], listings: [] },
    lotExpiry: new Map(),
    pendingReports: [],
    pendingProducerReports: [],
    ...extra,
  };
}

const kinds = (i: TodoInput) => buildTodos(i).map((t) => t.kind);

describe("beneficiary: service fees (M11)", () => {
  const FEE = (50n * 10n ** 18n).toString();
  const data = (s: TodoInput["seasons"][number], fees: string[]) =>
    input({
      seasons: [s],
      portfolio: {
        lots: [],
        claimables: [],
        listings: [],
        beneficiary_of: fees.map((fee, i) => treeSeason(1, i + 1, true, fee)),
      },
    });

  it("asks to pay what is still due, with the plan deadline", () => {
    const [todo] = buildTodos(data(season(1), [FEE, FEE, "0"]));
    expect(todo).toMatchObject({
      kind: "pay-fee",
      title: "Hizmet bedelini ödeyin · 2026/27",
      detail: "2 ağaç · 100 SIM",
      deadlineDay: 55,
      daysLeft: 5,
      href: "/seasons/1",
      action: true,
    });
  });

  it("is gone after the deadline, once paid, or outside Locked", () => {
    expect(kinds({ ...data(season(1), [FEE]), today: 55 })).toEqual(["pay-fee"]);
    expect(kinds({ ...data(season(1), [FEE]), today: 56 })).toEqual([]);
    expect(kinds(data(season(1), ["0", "0"]))).toEqual([]);
    expect(kinds(data(season(1, { state: "Harvesting" }), [FEE]))).toEqual([]);
  });
});

describe("beneficiary: unplanned trees", () => {
  const data = (s: TodoInput["seasons"][number], planned = false) =>
    input({
      seasons: [s],
      portfolio: {
        lots: [],
        claimables: [],
        listings: [],
        beneficiary_of: [treeSeason(1, 1, planned), treeSeason(1, 2, planned)],
      },
    });

  it("shows my unplanned trees until the plan deadline, with the days left", () => {
    const [todo] = buildTodos(data(season(1)));
    expect(todo).toMatchObject({
      kind: "plan-beneficiary",
      detail: "2 ağacınızın günü yok",
      deadlineDay: 55,
      daysLeft: 5,
      href: "/seasons/1",
      action: true,
    });
  });

  it("the deadline day itself still counts; the day after it is gone", () => {
    expect(buildTodos({ ...data(season(1)), today: 55 })[0]?.daysLeft).toBe(0);
    expect(kinds({ ...data(season(1)), today: 56 })).toEqual([]);
  });

  it("disappears once planned, or when the season is not Locked", () => {
    expect(kinds(data(season(1), true))).toEqual([]);
    expect(kinds(data(season(1, { state: "Snapshotting" })))).toEqual([]);
  });
});

describe("producer: unplanned trees after the deadline", () => {
  const mine = season(2, { producer: ME, plan_deadline_day: 47, planned: 7 });

  it("needs the producer role and my season, after the deadline", () => {
    expect(buildTodos(input({ seasons: [mine] }, ["PRODUCER_ROLE"]))[0]).toMatchObject({
      kind: "plan-producer",
      detail: "3 ağacın günü yok",
      deadlineDay: 61,
      daysLeft: 11,
      href: "/producer",
    });
    expect(kinds(input({ seasons: [mine] }))).toEqual([]); // no role
    expect(kinds(input({ seasons: [{ ...mine, producer: OTHER }] }, ["PRODUCER_ROLE"]))).toEqual([]);
    expect(kinds(input({ seasons: [{ ...mine, plan_deadline_day: 50 }] }, ["PRODUCER_ROLE"]))).toEqual([]);
    expect(kinds(input({ seasons: [{ ...mine, planned: 10 }] }, ["PRODUCER_ROLE"]))).toEqual([]);
  });
});

describe("reports awaiting approval", () => {
  it("an auditor acts on others' pending reports, not on their own", () => {
    const reports = [
      { report_id: 1, season_id: 1, submitter: OTHER },
      { report_id: 2, season_id: 1, submitter: ME },
    ];
    expect(buildTodos(input({ pendingReports: reports }, ["AUDITOR_ROLE"]))[0]).toMatchObject({
      kind: "reports-auditor",
      detail: "1 rapor",
      action: true,
      href: "/auditor",
    });
    expect(kinds(input({ pendingReports: reports }))).toEqual([]); // no auditor role
    expect(kinds(input({ pendingReports: [reports[1]!] }, ["AUDITOR_ROLE"]))).toEqual([]);
  });

  it("a producer only sees theirs as information, not counted in the badge", () => {
    const items = buildTodos(
      input({ pendingProducerReports: [{ report_id: 3, season_id: 1 }] }, ["PRODUCER_ROLE"]),
    );
    expect(items).toMatchObject([{ kind: "reports-producer", action: false }]);
    expect(actionCount(items)).toBe(0);
  });
});

describe("claimable shares", () => {
  const data = (today: number) =>
    input({
      today,
      lotExpiry: new Map([
        [1, 60],
        [2, 45],
      ]),
      portfolio: {
        lots: [],
        beneficiary_of: [],
        listings: [],
        claimables: [
          { lot_id: 1, claimable: 28_000 },
          { lot_id: 2, claimable: 5_000 },
        ],
      },
    });

  it("counts active lots only; an expired share is not an action", () => {
    expect(buildTodos(data(TODAY))[0]).toMatchObject({
      kind: "claim",
      detail: "28 kg · 1 parti",
      deadlineDay: 60,
      daysLeft: 10,
      href: "/#talep",
    });
  });

  it("is gone once every share has expired", () => {
    expect(kinds(data(61))).toEqual([]);
  });
});

describe("products and listings expiring soon", () => {
  const lots = (expiry: number, balance = 10_000) =>
    input({
      lotExpiry: new Map([[5, expiry]]),
      portfolio: {
        claimables: [],
        beneficiary_of: [],
        listings: [],
        lots: [{ lot_id: 5, balance, status: "Active" }],
      },
    });

  it(`warns from ${EXPIRY_WARNING_DAYS} days before the last day until that day`, () => {
    expect(buildTodos(lots(TODAY + EXPIRY_WARNING_DAYS))[0]).toMatchObject({
      kind: "lot-expiring",
      daysLeft: EXPIRY_WARNING_DAYS,
      href: "/lots/5",
    });
    expect(kinds(lots(TODAY + EXPIRY_WARNING_DAYS + 1))).toEqual([]);
    expect(buildTodos(lots(TODAY))[0]?.daysLeft).toBe(0);
    expect(kinds(lots(TODAY - 1))).toEqual([]); // expired: nothing to do any more
    expect(kinds(lots(TODAY + 1, 0))).toEqual([]); // nothing held
  });

  it("warns about my open listings that stop being buyable soon", () => {
    const items = buildTodos(
      input({
        portfolio: {
          lots: [],
          claimables: [],
          beneficiary_of: [],
          listings: [
            listing(1, TODAY + 2),
            listing(2, TODAY + 20),
            listing(3, null),
            listing(4, TODAY + 1, "closed"),
            listing(5, TODAY - 1),
            { ...listing(6, TODAY + 1), seller: OTHER },
          ],
        },
      }),
    );
    expect(items.map((t) => t.id)).toEqual(["listing-expiring:1"]);
    expect(items[0]).toMatchObject({ daysLeft: 2, href: "/lots/3" });
  });
});

describe("ordering and texts", () => {
  it("nearest deadline first, then items without one, information last", () => {
    const items = buildTodos(
      input(
        {
          seasons: [season(1)],
          lotExpiry: new Map([
            [5, TODAY + 1],
            [1, TODAY + 30],
          ]),
          pendingReports: [{ report_id: 1, season_id: 1, submitter: OTHER }],
          pendingProducerReports: [{ report_id: 1, season_id: 1 }],
          portfolio: {
            lots: [{ lot_id: 5, balance: 1_000, status: "Active" }],
            claimables: [{ lot_id: 1, claimable: 1_000 }],
            beneficiary_of: [treeSeason(1, 1, false)],
            listings: [],
          },
        },
        ["AUDITOR_ROLE", "PRODUCER_ROLE"],
      ),
    );
    expect(items.map((t) => [t.kind, t.daysLeft])).toEqual([
      ["lot-expiring", 1],
      ["plan-beneficiary", 5],
      ["claim", 30],
      ["reports-auditor", null],
      ["reports-producer", null],
    ]);
    expect(actionCount(items)).toBe(4);
  });

  it("says how many days are left", () => {
    expect(daysLeftText(3)).toBe("3 gün kaldı");
    expect(daysLeftText(1)).toBe("1 gün kaldı");
    expect(daysLeftText(0)).toBe("son gün bugün");
    expect(daysLeftText(null)).toBe("");
  });
});
