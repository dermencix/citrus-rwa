/**
 * Small SVG charts for the analytics page (dataviz method: fixed-order categorical slots, thin
 * marks, 2px surface gaps, hover tooltips, a legend for >= 2 series and a table view beside each
 * chart because three slots sit below 3:1 contrast).
 */
import { type ReactNode, useRef, useState } from "react";

export const SERIES = [
  "var(--color-series-1)",
  "var(--color-series-2)",
  "var(--color-series-3)",
  "var(--color-series-4)",
  "var(--color-series-5)",
] as const;

/** Slot i in fixed order; past the last slot, series must be folded into "Other" instead. */
export const seriesColor = (i: number): string => SERIES[i % SERIES.length] ?? SERIES[0];

export type Segment = { key: string; label: string; value: number };

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-stone-600">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ background: i.color }} />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

function Tooltip({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  return (
    <div
      className="pointer-events-none absolute z-10 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs shadow-md"
      style={{ left: x, top: y, transform: "translate(-50%, calc(-100% - 8px))" }}
    >
      {children}
    </div>
  );
}

/**
 * Horizontal stacked bars, one row per category; segments share fixed colors across rows.
 * `scale` is the value of a full-width bar (pass the largest row total to compare rows).
 */
export function StackedBars({
  rows,
  segments,
  format,
  scale,
}: {
  rows: { label: string; values: Record<string, number> }[];
  segments: { key: string; label: string }[];
  format: (v: number) => string;
  scale?: number;
}) {
  const [hover, setHover] = useState<{ x: number; y: number; text: ReactNode }>();
  const root = useRef<HTMLDivElement>(null);
  const totals = rows.map((r) => segments.reduce((s, seg) => s + (r.values[seg.key] ?? 0), 0));
  const max = scale ?? Math.max(1, ...totals);
  return (
    <div ref={root} className="relative space-y-3" onMouseLeave={() => setHover(undefined)}>
      <Legend items={segments.map((s, i) => ({ label: s.label, color: seriesColor(i) }))} />
      {rows.map((row, r) => {
        let offset = 0;
        return (
          <div key={row.label} className="grid grid-cols-[7rem_1fr] items-center gap-3">
            <div className="truncate text-xs text-stone-600" title={row.label}>
              {row.label}
            </div>
            <svg className="h-5 w-full overflow-visible" role="img" aria-label={row.label}>
              {segments.map((seg, i) => {
                const value = row.values[seg.key] ?? 0;
                if (value <= 0) return null;
                const x = (offset / max) * 100;
                const w = (value / max) * 100;
                offset += value;
                return (
                  <rect
                    key={seg.key}
                    x={`${x}%`}
                    width={`${w}%`}
                    y={0}
                    height={20}
                    rx={4}
                    fill={seriesColor(i)}
                    // 2px surface-colored ring = the gap between adjacent segments.
                    stroke="white"
                    strokeWidth={2}
                    onMouseMove={(e) => {
                      const box = root.current?.getBoundingClientRect();
                      if (!box) return;
                      setHover({
                        x: e.clientX - box.left,
                        y: e.clientY - box.top,
                        text: (
                          <>
                            <b>{row.label}</b> · {seg.label}: {format(value)}
                            <span className="text-stone-400"> / {format(totals[r] ?? 0)}</span>
                          </>
                        ),
                      });
                    }}
                  />
                );
              })}
              {totals[r] === 0 && (
                <line
                  x1="0"
                  x2="100%"
                  y1="10"
                  y2="10"
                  stroke="var(--color-chart-axis)"
                  strokeDasharray="2 3"
                />
              )}
            </svg>
          </div>
        );
      })}
      {hover && (
        <Tooltip x={hover.x} y={hover.y}>
          {hover.text}
        </Tooltip>
      )}
    </div>
  );
}

const W = 640;
const H = 220;
const PAD = { top: 12, right: 12, bottom: 24, left: 52 };

function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0];
  const step = 10 ** Math.floor(Math.log10(max / count));
  const nice = [1, 2, 2.5, 5, 10].map((m) => m * step).find((s) => max / s <= count) ?? step * 10;
  return Array.from({ length: Math.floor(max / nice) + 1 }, (_, i) => i * nice);
}

export type Band = {
  label: string;
  color: string;
  points: { x: number; lo: number; mid: number; hi: number }[];
};

/** Line chart over days with a crosshair tooltip. One shared y-axis (never dual). An optional band
 * draws a forecast interval (filled) and its median (dashed) after the observed series. */
export function LineChart({
  series,
  band,
  formatY,
  formatX,
}: {
  series: { label: string; points: { x: number; y: number }[] }[];
  band?: Band;
  formatY: (v: number) => string;
  formatX: (v: number) => string;
}) {
  const [hoverX, setHoverX] = useState<number>();
  const bandPoints = band?.points ?? [];
  const xs = [...series.flatMap((s) => s.points.map((p) => p.x)), ...bandPoints.map((p) => p.x)];
  const ys = [...series.flatMap((s) => s.points.map((p) => p.y)), ...bandPoints.map((p) => p.hi)];
  if (xs.length === 0) return <p className="py-6 text-center text-sm text-stone-500">Veri yok.</p>;
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const ticks = niceTicks(Math.max(...ys) * 1.05);
  const yMax = ticks[ticks.length - 1] || 1;
  const sx = (x: number) => PAD.left + ((x - x0) / Math.max(1, x1 - x0)) * (W - PAD.left - PAD.right);
  const sy = (y: number) => H - PAD.bottom - (y / yMax) * (H - PAD.top - PAD.bottom);
  const nearest = (s: (typeof series)[number], x: number) =>
    s.points.reduce((best, p) => (Math.abs(p.x - x) < Math.abs(best.x - x) ? p : best), s.points[0]!);
  const bandAt = (x: number) =>
    bandPoints.length > 0 && x >= bandPoints[0]!.x && x <= bandPoints[bandPoints.length - 1]!.x
      ? bandPoints.reduce((best, p) => (Math.abs(p.x - x) < Math.abs(best.x - x) ? p : best))
      : undefined;
  const legend = [
    ...series.map((s, i) => ({ label: s.label, color: seriesColor(i) })),
    ...(band ? [{ label: band.label, color: band.color }] : []),
  ];
  const hoveredBand = hoverX === undefined ? undefined : bandAt(hoverX);

  return (
    <div className="relative space-y-2">
      {legend.length > 1 && <Legend items={legend} />}
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full"
        role="img"
        aria-label="Fiyat grafiği"
        onMouseMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const px = ((e.clientX - box.left) / box.width) * W;
          const x = x0 + ((px - PAD.left) / (W - PAD.left - PAD.right)) * (x1 - x0);
          setHoverX(Math.min(x1, Math.max(x0, Math.round(x))));
        }}
        onMouseLeave={() => setHoverX(undefined)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={W - PAD.right} y1={sy(t)} y2={sy(t)} stroke="var(--color-chart-grid)" />
            <text
              x={PAD.left - 6}
              y={sy(t)}
              textAnchor="end"
              dominantBaseline="middle"
              className="fill-stone-500 text-[10px]"
            >
              {formatY(t)}
            </text>
          </g>
        ))}
        <line
          x1={PAD.left}
          x2={W - PAD.right}
          y1={H - PAD.bottom}
          y2={H - PAD.bottom}
          stroke="var(--color-chart-axis)"
        />
        {[...new Set([x0, Math.round((x0 + x1) / 2), x1])].map((x) => (
          <text key={x} x={sx(x)} y={H - 6} textAnchor="middle" className="fill-stone-500 text-[10px]">
            {formatX(x)}
          </text>
        ))}
        {band && bandPoints.length > 1 && (
          <g>
            <polygon
              points={[
                ...bandPoints.map((p) => `${sx(p.x)},${sy(p.hi)}`),
                ...[...bandPoints].reverse().map((p) => `${sx(p.x)},${sy(p.lo)}`),
              ].join(" ")}
              fill={band.color}
              fillOpacity={0.18}
              stroke="none"
            />
            <polyline
              points={bandPoints.map((p) => `${sx(p.x)},${sy(p.mid)}`).join(" ")}
              fill="none"
              stroke={band.color}
              strokeWidth={2}
              strokeDasharray="5 4"
            />
          </g>
        )}
        {series.map((s, i) => (
          <polyline
            key={s.label}
            points={s.points.map((p) => `${sx(p.x)},${sy(p.y)}`).join(" ")}
            fill="none"
            stroke={seriesColor(i)}
            strokeWidth={2}
            strokeLinejoin="round"
          />
        ))}
        {hoverX !== undefined && (
          <g>
            <line
              x1={sx(hoverX)}
              x2={sx(hoverX)}
              y1={PAD.top}
              y2={H - PAD.bottom}
              stroke="var(--color-chart-axis)"
            />
            {series.map((s, i) => {
              const p = nearest(s, hoverX);
              return (
                <circle
                  key={s.label}
                  cx={sx(p.x)}
                  cy={sy(p.y)}
                  r={4}
                  fill={seriesColor(i)}
                  stroke="white"
                  strokeWidth={2}
                />
              );
            })}
          </g>
        )}
      </svg>
      {hoverX !== undefined && (
        <div className="pointer-events-none absolute top-0 right-0 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs shadow-md">
          <div className="font-medium">{formatX(hoverX)}</div>
          {series.map((s, i) => (
            <div key={s.label} className="flex items-center gap-1.5">
              <span className="size-2 rounded-sm" style={{ background: seriesColor(i) }} />
              {s.label}: {formatY(nearest(s, hoverX).y)}
            </div>
          ))}
          {band && hoveredBand && (
            <div className="flex items-center gap-1.5">
              <span className="size-2 rounded-sm" style={{ background: band.color }} />
              {band.label}: {formatY(hoveredBand.mid)} ({formatY(hoveredBand.lo)}–{formatY(hoveredBand.hi)})
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Vertical bars over days (single series), per-bar hover tooltip. */
export function DayBars({
  points,
  formatY,
  formatX,
  label,
}: {
  points: { x: number; y: number }[];
  formatY: (v: number) => string;
  formatX: (v: number) => string;
  label: string;
}) {
  const [hover, setHover] = useState<number>();
  if (points.length === 0) return <p className="py-6 text-center text-sm text-stone-500">Henüz alım yok.</p>;
  const [x0, x1] = [Math.min(...points.map((p) => p.x)), Math.max(...points.map((p) => p.x))];
  const ticks = niceTicks(Math.max(...points.map((p) => p.y)) * 1.05);
  const yMax = ticks[ticks.length - 1] || 1;
  const span = Math.max(1, x1 - x0 + 1);
  const band = (W - PAD.left - PAD.right) / span;
  const sx = (x: number) => PAD.left + (x - x0) * band;
  const sy = (y: number) => H - PAD.bottom - (y / yMax) * (H - PAD.top - PAD.bottom);
  const hovered = points.find((p) => p.x === hover);
  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full"
        role="img"
        aria-label={label}
        onMouseLeave={() => setHover(undefined)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={W - PAD.right} y1={sy(t)} y2={sy(t)} stroke="var(--color-chart-grid)" />
            <text
              x={PAD.left - 6}
              y={sy(t)}
              textAnchor="end"
              dominantBaseline="middle"
              className="fill-stone-500 text-[10px]"
            >
              {formatY(t)}
            </text>
          </g>
        ))}
        {points.map((p) => (
          <g key={p.x} onMouseEnter={() => setHover(p.x)}>
            {/* Hit target taller and wider than the mark. */}
            <rect x={sx(p.x)} y={PAD.top} width={band} height={H - PAD.top - PAD.bottom} fill="transparent" />
            <rect
              x={sx(p.x) + Math.min(1, band / 4)}
              y={sy(p.y)}
              width={Math.max(1, band - 2)}
              height={H - PAD.bottom - sy(p.y)}
              rx={Math.min(4, band / 3)}
              fill="var(--color-series-1)"
              opacity={hover === undefined || hover === p.x ? 1 : 0.55}
            />
          </g>
        ))}
        <line
          x1={PAD.left}
          x2={W - PAD.right}
          y1={H - PAD.bottom}
          y2={H - PAD.bottom}
          stroke="var(--color-chart-axis)"
        />
        {[...new Set([x0, x1])].map((x) => (
          <text
            key={x}
            x={sx(x) + band / 2}
            y={H - 6}
            textAnchor="middle"
            className="fill-stone-500 text-[10px]"
          >
            {formatX(x)}
          </text>
        ))}
      </svg>
      {hovered && (
        <div className="pointer-events-none absolute top-0 right-0 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs shadow-md">
          <b>{formatX(hovered.x)}</b> · {label}: {formatY(hovered.y)}
        </div>
      )}
    </div>
  );
}
