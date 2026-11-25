import { describe, expect, it } from "vitest";

import type { S } from "./api";
import { riskCell, stripWeeks } from "./riskStrip";

const week = (n: number): S["WeekRiskOut"] => ({
  week: n,
  start: "2024-09-01",
  p_frost: n / 100,
  p_hard_frost: 0,
  rain_day_share: 0,
  p_heat: 0,
});

const cal = (todayWeek: number, weeks: number[]): S["RiskCalendarOut"] => ({
  location: "kumluca",
  available: true,
  today_week: todayWeek,
  weeks: weeks.map(week),
});

describe("risk strip", () => {
  it("covers today's week to the lot's last day", () => {
    const all = Array.from({ length: 52 }, (_, i) => i);
    // Day 10 to day 24: weeks 10, 11 and 12 of the climatology (offsets 0..2).
    expect(stripWeeks(cal(10, all), 10, 24).map((w) => [w.offset, w.week.week])).toEqual([
      [0, 10],
      [1, 11],
      [2, 12],
    ]);
    // The last day today: one week.
    expect(stripWeeks(cal(10, all), 10, 10)).toHaveLength(1);
  });

  it("wraps into the next marketing year and skips weeks without data", () => {
    expect(stripWeeks(cal(51, [51, 1]), 0, 14).map((w) => [w.offset, w.week.week])).toEqual([
      [0, 51],
      [2, 1],
    ]);
  });

  it("has nothing without real weather or after the lot's last day", () => {
    expect(stripWeeks({ location: "kumluca", available: false, weeks: [] }, 0, 30)).toEqual([]);
    expect(stripWeeks(cal(3, [3]), 40, 30)).toEqual([]);
  });

  it("formats a probability", () => {
    expect([riskCell(0), riskCell(0.004), riskCell(0.125)]).toEqual(["·", "·", "%13"]);
  });
});
