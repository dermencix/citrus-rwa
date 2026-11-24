import { describe, expect, it } from "vitest";

import type { S } from "./api";
import {
  candlePoints,
  candleSummary,
  dayToTime,
  fanLines,
  periodStart,
  referencePoints,
  startDate,
  tradePoints,
  volumePoints,
  vwapPoints,
} from "./candles";
import { gramsToChartKg, weiPerGramToChartPrice } from "./units";

const P = 10n ** 13n; // wei per gram of 0.01 SIM/kg
const wei = (centsPerKg: number) => (BigInt(centsPerKg) * P).toString();

function candle(day: number, open: number, close: number, volume = 2_000): S["CandleOut"] {
  return {
    day,
    date: null,
    open: wei(open),
    high: wei(Math.max(open, close)),
    low: wei(Math.min(open, close)),
    close: wei(close),
    vwap: wei(Math.round((open + close) / 2)),
    volume,
    notional: "0",
    trades: 2,
    lots: 1,
    pending: 0,
  };
}

describe("units for the chart", () => {
  it("cuts prices to the 0.01 SIM/kg tick and grams to kg", () => {
    expect(weiPerGramToChartPrice(wei(2510))).toBe(25.1);
    expect(weiPerGramToChartPrice(BigInt(wei(2510)) + 9n)).toBe(25.1); // below a tick: dropped
    expect(gramsToChartKg(41_770)).toBe(41.77);
  });
});

describe("sim calendar", () => {
  it("day 0 from the clock, days as business days", () => {
    const start = startDate({ day: 63, date: "2026-11-03" });
    expect(start?.toISOString().slice(0, 10)).toBe("2026-09-01");
    expect(dayToTime(0, start)).toBe("2026-09-01");
    expect(dayToTime(63, start)).toBe("2026-11-03");
    expect(dayToTime(400, start)).toBe("2027-10-06");
  });

  it("without a start date a day is 86 400 seconds", () => {
    expect(startDate({ day: 5, date: null })).toBeNull();
    expect(startDate(undefined)).toBeNull();
    expect(dayToTime(3, null)).toBe(259_200);
  });
});

describe("candles", () => {
  const start = startDate({ day: 0, date: "2026-09-01" });
  const candles = [candle(5, 2500, 2600), candle(3, 2600, 2500), candle(5, 2550, 2550)];

  it("are sorted, one per day (the last wins), with no filled-in days", () => {
    const points = candlePoints(candles, start);
    expect(points.map((p) => p.time)).toEqual(["2026-09-04", "2026-09-06"]);
    expect(points[1]).toEqual({ time: "2026-09-06", open: 25.5, high: 25.5, low: 25.5, close: 25.5 });
  });

  it("colour the volume by the candle's direction", () => {
    const [down, flat] = volumePoints(candles, start);
    expect(down?.value).toBe(2);
    expect(down?.color.startsWith("#b91c1c")).toBe(true); // closed lower
    expect(flat?.color.startsWith("#15803d")).toBe(true);
  });

  it("give the index line from the VWAP", () => {
    expect(vwapPoints([candle(3, 2400, 2600)], start)).toEqual([{ time: "2026-09-04", value: 25 }]);
  });

  it("summarise in one line", () => {
    expect(candleSummary([])).toBe("Bu aralıkta işlem yok.");
    expect(candleSummary([candle(3, 2600, 2500), candle(5, 2500, 2510, 1_500)])).toBe(
      "2 mum · 4 işlem · 3,5 kg · son 25,10 SIM/kg",
    );
  });
});

describe("reference and forecast", () => {
  const prices: S["PricesOut"] = {
    series: [
      {
        crop_id: 1,
        grade: 2,
        points: [
          { day: 7, price_per_gram: wei(2000), source: "sim" },
          { day: 0, price_per_gram: wei(1900), source: "sim" },
        ],
      },
    ],
    hal_daily: [],
  };

  it("takes the crop and grade's reference, sorted", () => {
    expect(referencePoints(prices, 1, 2, null)).toEqual([
      { time: 0, value: 19 },
      { time: 604_800, value: 20 },
    ]);
    expect(referencePoints(prices, 1, 1, null)).toEqual([]);
    expect(referencePoints(undefined, 1, 2, null)).toEqual([]);
  });

  const forecast = {
    crop_id: 1,
    day: 10,
    available: true,
    origin_day: 7,
    origin_price_per_gram: wei(2000),
    points: [
      {
        horizon: 1,
        family: "combo",
        cutoff: "2026-09-01",
        target_day: 14,
        q05: "0",
        q10: wei(1800),
        q50: wei(2050),
        q90: wei(2300),
        q95: "0",
      },
    ],
  } as S["ForecastOut"];

  it("draws the fan from the origin, only for grade B", () => {
    const fan = fanLines(forecast, 2, null);
    expect(fan?.mid).toEqual([
      { time: 604_800, value: 20 },
      { time: 1_209_600, value: 20.5 },
    ]);
    expect(fan?.lo[1]?.value).toBe(18);
    expect(fan?.hi[1]?.value).toBe(23);
    expect(fanLines(forecast, 1, null)).toBeNull();
    expect(fanLines({ ...forecast, available: false }, 2, null)).toBeNull();
  });
});

describe("trade view", () => {
  it("numbers the trades in engine order", () => {
    const trade = (fill_id: number, day: number, cents: number) =>
      ({ fill_id, day, price_per_gram: wei(cents) }) as S["SpotTradeOut"];
    const points = tradePoints([trade(9, 4, 2600), trade(2, 3, 2500)]);
    expect(points.map((p) => [p.time, p.day, p.value])).toEqual([
      [1, 3, 25],
      [2, 4, 26],
    ]);
  });
});

describe("periods", () => {
  // 2026-09-02 is a Wednesday: day 5 is Monday 7 September, day 29 is 1 October (as the API's tests).
  const start = startDate({ day: 0, date: "2026-09-02" });

  it("follow the API's calendar rule", () => {
    expect(periodStart(13, "week", start)).toBe(12);
    expect(periodStart(3, "week", start)).toBe(0); // the first week starts on day 0, not Monday (-2)
    expect(periodStart(29, "month", start)).toBe(29);
    expect(periodStart(28, "month", start)).toBe(0);
    expect(periodStart(13, "day", start)).toBe(13);
    expect(periodStart(61, "month", null)).toBe(60);
    expect(periodStart(9, "week", null)).toBe(7);
  });

  it("put the reference on the candles' periods, with the period's last price", () => {
    const prices: S["PricesOut"] = {
      series: [
        {
          crop_id: 1,
          grade: 1,
          points: [5, 6, 11, 12].map((day) => ({ day, price_per_gram: wei(2000 + day), source: "sim" })),
        },
      ],
      hal_daily: [],
    };
    expect(referencePoints(prices, 1, 1, start, "week")).toEqual([
      { time: "2026-09-07", value: 20.11 },
      { time: "2026-09-14", value: 20.12 },
    ]);
  });
});
