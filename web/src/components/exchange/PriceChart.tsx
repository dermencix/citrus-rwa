/**
 * The trading terminal's price chart (M8.2, ADR-0012): a lot's or a product's candles on the sim
 * calendar, volume, the product index, the Hal reference and the M6.1 fan; or the trade view, one
 * point per trade in engine order; indicators (M8.3) over the reference or the candles, RSI and MACD
 * in panes under the price. Loaded lazily: the chart library stays out of the main bundle.
 *
 * Attribution (Apache 2.0 NOTICE): TradingView Lightweight Charts™, Copyright (c) 2025 TradingView,
 * Inc. https://www.tradingview.com/ — the chart shows TradingView's attribution logo, the page links it.
 */
import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  type IChartApi,
  type ISeriesApi,
  LineSeries,
  LineStyle,
  type SeriesType,
  type Time,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";

import { HonestyBadge } from "../HonestyBadge";
import type { S } from "../../lib/api";
import {
  candlePoints,
  candleSummary,
  dayToTime,
  DOWN,
  FORECAST_GRADE,
  fanLines,
  type Interval,
  referencePoints,
  startDate,
  tradePoints,
  UP,
  volumePoints,
  vwapPoints,
} from "../../lib/candles";
import {
  COLORS,
  DEFAULT_SETTINGS,
  type IndicatorSettings,
  type IndicatorView,
  indicatorLines,
  label,
  type PeriodKind,
  sourcePoints,
} from "../../lib/indicatorLines";
import { INDICATORS } from "../../lib/indicators";
import { useCandles, useClock, useForecast, usePrices, useSpotTrades } from "../../lib/queries";
import { Empty } from "../ui";

const REF = "#78716c"; // stone-500
const INDEX = "#ea580c"; // brand-600
const FAN = "#2563eb";
const HEIGHT = 340;
const SUB_PANE = 110; // RSI and MACD panes
const PAD_DAYS: Record<Interval, number> = { day: 14, week: 42, month: 120 };

const INTERVALS: { key: Interval; label: string }[] = [
  { key: "day", label: "Gün" },
  { key: "week", label: "Hafta" },
  { key: "month", label: "Ay" },
];

const price = (p: number) =>
  p.toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function baseOptions() {
  return {
    autoSize: true,
    height: HEIGHT,
    layout: { background: { color: "#ffffff" }, textColor: "#44403c", attributionLogo: true },
    grid: { vertLines: { color: "#f5f5f4" }, horzLines: { color: "#f5f5f4" } },
    rightPriceScale: { borderColor: "#e7e5e4" },
    timeScale: { borderColor: "#e7e5e4" },
    localization: { locale: "tr-TR", priceFormatter: price },
  };
}

/** A chart for the lifetime of the component; series are created once and fed with setData. */
function useChart(make: (chart: IChartApi) => void) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const makeRef = useRef(make);
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, baseOptions());
    chart.current = c;
    makeRef.current(c);
    return () => {
      chart.current = null;
      c.remove();
    };
  }, []);
  return { box, chart };
}

type View = { from: Time; to: Time } | "fit" | null;

/** Shows the wanted time range once the chart has a width, and again on every resize: the first
 *  layout passes through narrower widths, and a range kept by bar spacing would drift. */
function applyView(chart: IChartApi, wanted: { current: View }) {
  const view = wanted.current;
  const scale = chart.timeScale();
  if (view === null || scale.width() === 0) return;
  if (view === "fit") scale.fitContent();
  else scale.setVisibleRange(view);
}

interface Layers {
  candles: S["CandleOut"][];
  index: S["CandleOut"][];
  reference: ReturnType<typeof referencePoints>;
  fan: ReturnType<typeof fanLines>;
  start: Date | null;
  show: { index: boolean; reference: boolean; fan: boolean };
  interval: Interval;
  indicators: IndicatorView;
}

function CandleChart({ layers }: { layers: Layers }) {
  const series = useRef<Record<string, ISeriesApi<SeriesType>>>({});
  const extra = useRef(new Map<string, { series: ISeriesApi<SeriesType>; pane: number }>());
  const fitted = useRef("");
  const wanted = useRef<View>(null);
  const { box, chart } = useChart((c) => {
    // The chart has no size until the first layout: a view set before that is lost on resize.
    c.timeScale().subscribeSizeChange(() => applyView(c, wanted));
    extra.current.clear(); // a new chart (StrictMode mounts twice): the old one's series are gone
    fitted.current = "";
    const s = series.current;
    s.reference = c.addSeries(LineSeries, {
      color: REF,
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    s.fanLo = c.addSeries(LineSeries, {
      color: FAN,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    s.fanMid = c.addSeries(LineSeries, {
      color: FAN,
      lineWidth: 2,
      lineStyle: LineStyle.Dotted,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    s.fanHi = c.addSeries(LineSeries, {
      color: FAN,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    s.index = c.addSeries(LineSeries, {
      color: INDEX,
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    s.candles = c.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      borderVisible: false,
      wickUpColor: UP,
      wickDownColor: DOWN,
    });
    s.volume = c.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    s.volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  });

  useEffect(() => {
    const s = series.current;
    const { candles, index, reference, fan, start, show } = layers;
    const set = (key: string, data: { time: string | number }[], visible = true) => {
      const one = s[key];
      if (!one) return;
      one.setData(visible ? (data as { time: Time }[] as never) : []);
    };
    set("candles", candlePoints(candles, start));
    set("volume", volumePoints(candles, start));
    set("index", vwapPoints(index, start), show.index);
    set("reference", reference, show.reference);
    set("fanLo", fan?.lo ?? [], show.fan);
    set("fanMid", fan?.mid ?? [], show.fan);
    set("fanHi", fan?.hi ?? [], show.fan);
    if (chart.current) drawIndicators(chart.current, extra.current, layers.indicators);
    // The first view: the trades' period with some room, not the reference's whole history. Set
    // again when another layer arrives (it widens the time scale), not on live updates.
    const first = candles[0];
    const last = candles.at(-1);
    const key = [candles.length > 0, reference.length > 0, index.length > 0, Boolean(fan)].join();
    if (fitted.current !== key) {
      fitted.current = key;
      const pad = PAD_DAYS[layers.interval];
      wanted.current =
        first && last
          ? {
              from: dayToTime(Math.max(0, first.day - pad), start) as Time,
              to: dayToTime(last.day + pad, start) as Time,
            }
          : "fit";
      if (chart.current) applyView(chart.current, wanted);
    }
  }, [layers, chart]);

  return <div ref={box} style={{ height: HEIGHT + layers.indicators.panes * SUB_PANE }} aria-hidden="true" />;
}

/** Indicator series come and go with the picker: a line whose pane changed is drawn again there. */
function drawIndicators(
  chart: IChartApi,
  drawn: Map<string, { series: ISeriesApi<SeriesType>; pane: number }>,
  view: IndicatorView,
) {
  const wanted = new Map(view.lines.map((l) => [l.key, l]));
  for (const [key, d] of drawn) {
    if (wanted.get(key)?.pane !== d.pane) {
      chart.removeSeries(d.series);
      drawn.delete(key);
    }
  }
  for (const line of view.lines) {
    let d = drawn.get(line.key);
    if (!d) {
      const common = { color: line.color, priceLineVisible: false, lastValueVisible: false };
      const series =
        line.kind === "histogram"
          ? chart.addSeries(HistogramSeries, common, line.pane)
          : chart.addSeries(
              LineSeries,
              {
                ...common,
                lineWidth: 1,
                lineStyle: line.dashed ? LineStyle.Dashed : LineStyle.Solid,
                crosshairMarkerVisible: false,
              },
              line.pane,
            );
      d = { series, pane: line.pane };
      drawn.set(line.key, d);
    }
    d.series.setData(line.points as { time: Time; value: number }[] as never);
  }
  sizePanes(chart);
}

/** Panes share the box by stretch factors (the price pane HEIGHT, each indicator pane SUB_PANE):
 *  the shares hold however late the box grows, unlike pixel heights. */
function sizePanes(chart: IChartApi) {
  chart.panes().forEach((pane, i) => pane.setStretchFactor(i === 0 ? HEIGHT : SUB_PANE));
}

function IndicatorPicker({
  settings,
  onChange,
}: {
  settings: IndicatorSettings;
  onChange: (s: IndicatorSettings) => void;
}) {
  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-600"
      aria-label="Göstergeler"
    >
      <label className="flex items-center gap-1">
        Gösterge kaynağı
        <select
          className="input w-auto py-0 text-xs"
          value={settings.source}
          onChange={(e) => onChange({ ...settings, source: e.target.value as IndicatorSettings["source"] })}
        >
          <option value="reference">Hal referansı</option>
          <option value="candles">Mum kapanışları</option>
        </select>
      </label>
      {INDICATORS.map((ind) => (
        <span key={ind.kind} className="flex items-center gap-1">
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={settings.on[ind.kind]}
              onChange={(e) =>
                onChange({ ...settings, on: { ...settings.on, [ind.kind]: e.target.checked } })
              }
            />
            <span className="inline-block h-0.5 w-4" style={{ backgroundColor: COLORS[ind.kind] }} />
            {ind.period === null ? label(ind.kind, settings) : ind.label}
          </label>
          {ind.period !== null && (
            <input
              type="number"
              min={2}
              max={100}
              aria-label={`${ind.label} dönemi`}
              className="input w-14 py-0 text-xs"
              value={settings.period[ind.kind as PeriodKind]}
              onChange={(e) => {
                const n = Math.round(Number(e.target.value));
                if (Number.isFinite(n) && n >= 2 && n <= 100)
                  onChange({ ...settings, period: { ...settings.period, [ind.kind]: n } });
              }}
            />
          )}
        </span>
      ))}
    </div>
  );
}

function TradeChart({ trades }: { trades: S["SpotTradeOut"][] }) {
  const line = useRef<ISeriesApi<"Line"> | null>(null);
  const points = useMemo(() => tradePoints(trades), [trades]);
  const days = useRef(new Map<number, string>());
  const wanted = useRef<View>(null);
  const shown = useRef(0);
  const { box, chart } = useChart((c) => {
    c.timeScale().subscribeSizeChange(() => applyView(c, wanted));
    c.applyOptions({
      timeScale: { tickMarkFormatter: (t: Time) => `#${String(t)}` },
      localization: {
        locale: "tr-TR",
        priceFormatter: price,
        timeFormatter: (t: Time) => days.current.get(Number(t)) ?? `#${String(t)}`,
      },
    });
    line.current = c.addSeries(LineSeries, { color: INDEX, lineWidth: 1, pointMarkersVisible: true });
  });
  useEffect(() => {
    days.current = new Map(points.map((p) => [p.time, `#${p.time} · gün ${p.day}`]));
    line.current?.setData(points.map((p) => ({ time: p.time as Time, value: p.value })));
    if (shown.current === 0 && points.length > 0) {
      shown.current = points.length; // all trades on first sight; later ones do not reset a zoom
      wanted.current = "fit";
      if (chart.current) applyView(chart.current, wanted);
    }
  }, [points, chart]);
  return <div ref={box} style={{ height: HEIGHT }} aria-hidden="true" />;
}

function Toggle({
  label,
  color,
  checked,
  onChange,
}: {
  label: string;
  color: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-1 text-xs text-stone-600">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="inline-block h-0.5 w-4" style={{ backgroundColor: color }} />
      {label}
    </label>
  );
}

export default function PriceChart({ lot, live }: { lot: S["LotOut"]; live: boolean }) {
  const [subject, setSubject] = useState<"lot" | "product">("lot");
  const [interval, setInterval] = useState<Interval>("day");
  const [view, setView] = useState<"candles" | "trades">("candles");
  const [show, setShow] = useState({ index: true, reference: true, fan: true });
  const [settings, setSettings] = useState<IndicatorSettings>(DEFAULT_SETTINGS);

  const start = startDate(useClock().data);
  const lotCandles = useCandles({ lot: lot.lot_id, interval }, live);
  const year = lotCandles.data?.marketing_year ?? undefined;
  const productQuery = { crop: lot.crop_id, grade: lot.grade, year, interval };
  const productCandles = useCandles(productQuery, live, lotCandles.data !== undefined);
  const tradeFilter = subject === "lot" ? { lot: lot.lot_id } : { crop: lot.crop_id, grade: lot.grade, year };
  const trades = useSpotTrades(tradeFilter, live);
  const prices = usePrices().data;
  const forecast = useForecast(lot.grade === FORECAST_GRADE ? lot.crop_id : undefined).data;

  const shown = (subject === "lot" ? lotCandles.data : productCandles.data)?.candles ?? [];
  const reference = referencePoints(prices, lot.crop_id, lot.grade, start, interval);
  const indicators = indicatorLines(settings, sourcePoints(settings, reference, shown, start), shown, start);
  const layers: Layers = {
    candles: shown,
    index: productCandles.data?.candles ?? [],
    reference,
    fan: fanLines(forecast, lot.grade, start, interval),
    start,
    show,
    interval,
    indicators,
  };
  const pending = shown.reduce((n, c) => n + c.pending, 0);
  const loading = lotCandles.isPending;

  return (
    <div className="space-y-2" data-testid="price-chart">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex gap-1" role="group" aria-label="Seri">
          {(
            [
              ["lot", "Parti"],
              ["product", "Ürün endeksi"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={subject === key}
              className={`btn py-0.5 text-xs ${subject === key ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setSubject(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex gap-1" role="group" aria-label="Görünüm">
          {(
            [
              ["candles", "Mum"],
              ["trades", "İşlemler"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={view === key}
              className={`btn py-0.5 text-xs ${view === key ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setView(key)}
            >
              {label}
            </button>
          ))}
        </div>
        {view === "candles" && (
          <div className="flex gap-1" role="group" aria-label="Aralık">
            {INTERVALS.map((i) => (
              <button
                key={i.key}
                type="button"
                aria-pressed={interval === i.key}
                className={`btn py-0.5 text-xs ${interval === i.key ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setInterval(i.key)}
              >
                {i.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {view === "candles" ? (
        <>
          <div className="flex flex-wrap gap-3">
            <Toggle
              label="Hal referansı (oyun)"
              color={REF}
              checked={show.reference}
              onChange={(v) => setShow({ ...show, reference: v })}
            />
            {subject === "lot" && (
              <Toggle
                label="Ürün endeksi (VWAP)"
                color={INDEX}
                checked={show.index}
                onChange={(v) => setShow({ ...show, index: v })}
              />
            )}
            {layers.fan && (
              <>
                <Toggle
                  label="Tahmin: B kalite, %80 aralık (as-of)"
                  color={FAN}
                  checked={show.fan}
                  onChange={(v) => setShow({ ...show, fan: v })}
                />
                <HonestyBadge kind="forecast" />
              </>
            )}
          </div>
          <IndicatorPicker settings={settings} onChange={setSettings} />
          {loading ? (
            <Empty>Yükleniyor…</Empty>
          ) : (
            <CandleChart
              key={`${subject}-${interval}`}
              layers={{ ...layers, show: { ...show, index: show.index && subject === "lot" } }}
            />
          )}
          <p className="text-xs text-stone-600" data-testid="price-chart-summary">
            {candleSummary(shown)}
            {pending > 0 && ` · ${pending} işlem zincirde henüz uzlaşmadı`}
          </p>
          {indicators.notes.length > 0 && (
            <ul className="text-xs text-amber-700" data-testid="indicator-notes">
              {indicators.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <>
          <TradeChart key={subject} trades={trades.data ?? []} />
          <p className="text-xs text-stone-600" data-testid="price-chart-summary">
            {trades.data?.length
              ? `${trades.data.length} işlem, motorun sırasıyla (saat değil).`
              : "Henüz işlem yok."}
          </p>
        </>
      )}
      <p className="text-xs text-stone-500">
        Zaman: sim takvimi; işlem olmayan dönemde mum yok. Mumlar motorun eşleşme anından; zincirde bozulan
        dolumlar çıkarılır. Göstergeler yalnızca dolu çubuklarla hesaplanır; geçmiş yetmeyince çizilmez.
        Tahmin Hal referansınındır, borsanın değil (doğrulamada seçilen model). Grafik:{" "}
        <a className="underline" href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
          TradingView Lightweight Charts™
        </a>{" "}
        (© TradingView, Inc., Apache 2.0).
      </p>
    </div>
  );
}
