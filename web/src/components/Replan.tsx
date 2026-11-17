import { useState } from "react";
import { useConnection } from "wagmi";

import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { useReports, useSeasonTrees } from "../lib/queries";
import {
  type ReplanTree,
  type Target,
  assignTargets,
  dayLoads,
  postponeTargets,
  previewReplan,
  seasonBlock,
  swapTargets,
} from "../lib/replan";
import { useSimCalendar } from "../lib/time";
import { harvestDaysSet } from "../lib/txChecks";
import { txStep } from "../lib/useTx";
import { TxButton } from "./TxButton";
import { Empty, Field, treeLabel } from "./ui";

type Mode = "postpone" | "assign" | "swap";

const MODES: { mode: Mode; label: string }[] = [
  { mode: "postpone", label: "Günü ertele / yay" },
  { mode: "assign", label: "Seçili ağaçlara gün ata" },
  { mode: "swap", label: "İki günü değiştir" },
];

const OPEN_REPORT = new Set(["Pending", "Approved"]);

/**
 * Producer bulk replanning (`producerSetHarvestDays`): build one move set, preview it with the
 * contract's rules (lib/replan.ts), then sign one transaction per MAX_BATCH trees.
 */
export function Replan({ season }: { season: S["SeasonOut"] }) {
  const contracts = useContracts();
  const { address } = useConnection();
  const treesQuery = useSeasonTrees(season.season_id);
  const reports = useReports({ season: season.season_id });
  const { today, shortDay, formatDay } = useSimCalendar();
  const [mode, setMode] = useState<Mode>("postpone");
  const [from, setFrom] = useState<number>();
  const [to, setTo] = useState<number>();
  const [toEnd, setToEnd] = useState<number>();
  const [other, setOther] = useState<number>();
  const [selected, setSelected] = useState<Set<number>>(new Set());

  if (!treesQuery.data || !reports.data) return <p className="text-xs text-stone-400">Plan yükleniyor…</p>;

  const status = new Map(reports.data.map((r) => [r.report_id, r.status]));
  const trees: ReplanTree[] = treesQuery.data.map((t) => ({
    tree_id: t.tree_id,
    planned: t.planned,
    harvest_day: t.harvest_day,
    openReport: t.latest_report_id != null && OPEN_REPORT.has(status.get(t.latest_report_id) ?? ""),
  }));
  const isProducer = address?.toLowerCase() === season.producer.toLowerCase();
  const block = seasonBlock(season, today, isProducer);
  const capacity = season.daily_capacity;
  const load = dayLoads(trees);

  const windowDays: number[] = [];
  for (let d = season.window_start_day; d <= season.window_end_day; d++) windowDays.push(d);
  const futureDays = windowDays.filter((d) => d >= today);
  const daysWithTrees = [...load.keys()].sort((a, b) => a - b);

  let targets: Target[] = [];
  if (mode === "postpone" && from !== undefined && to !== undefined) {
    targets = postponeTargets(trees, capacity, from, to, toEnd ?? to);
  } else if (mode === "assign" && to !== undefined) {
    targets = assignTargets([...selected], to);
  } else if (mode === "swap" && from !== undefined && other !== undefined && from !== other) {
    targets = swapTargets(trees, from, other);
  }
  const preview = targets.length > 0 ? previewReplan(season, trees, targets, today, isProducer) : undefined;
  const refused = preview?.checks.filter((c) => c.reason) ?? [];
  const label = (d: number | null) => (d === null ? "—" : shortDay(d));

  const daySelect = (
    value: number | undefined,
    set: (d: number | undefined) => void,
    days: number[],
    aria: string,
  ) => (
    <select
      className="input"
      aria-label={aria}
      value={value ?? ""}
      onChange={(e) => set(e.target.value === "" ? undefined : Number(e.target.value))}
    >
      <option value="">Gün seçin…</option>
      {days.map((d) => (
        <option key={d} value={d}>
          {formatDay(d)} ({load.get(d) ?? 0}/{capacity})
        </option>
      ))}
    </select>
  );

  return (
    <div className="space-y-4" data-testid={`replan-${season.season_id}`}>
      {/* Per-day load of the current plan. */}
      <div>
        <div className="label">Günlere göre plan (ağaç / kapasite)</div>
        <ul className="flex flex-wrap gap-1.5 text-xs" aria-label="Günlük plan">
          {windowDays.map((d) => {
            const n = load.get(d) ?? 0;
            const tone =
              n > capacity
                ? "border-red-300 bg-red-50 text-red-800"
                : n === capacity
                  ? "border-amber-300 bg-amber-50 text-amber-800"
                  : n > 0
                    ? "border-leaf-200 bg-leaf-50 text-leaf-800"
                    : "border-stone-200 text-stone-400";
            return (
              <li
                key={d}
                className={`rounded border px-1.5 py-0.5 tabular-nums ${tone} ${d < today ? "opacity-50" : ""}`}
                title={`${formatDay(d)}: ${n}/${capacity}`}
                data-day={d}
                data-load={n}
              >
                {shortDay(d)} · {n}/{capacity}
              </li>
            );
          })}
        </ul>
      </div>

      {block ? (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{block}</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Toplu işlem">
            {MODES.map((m) => (
              <button
                key={m.mode}
                type="button"
                role="radio"
                aria-checked={mode === m.mode}
                className={`btn py-1 text-xs ${mode === m.mode ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setMode(m.mode)}
              >
                {m.label}
              </button>
            ))}
          </div>

          {mode === "postpone" && (
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Taşınacak gün">{daySelect(from, setFrom, daysWithTrees, "Taşınacak gün")}</Field>
              <Field label="Yeni gün (ya da aralık başı)">
                {daySelect(to, setTo, futureDays, "Yeni gün")}
              </Field>
              <Field label="Aralık sonu" hint="Boşsa hepsi tek güne; doluysa kapasiteye göre yayılır">
                {daySelect(toEnd, setToEnd, futureDays, "Aralık sonu")}
              </Field>
            </div>
          )}
          {mode === "assign" && (
            <div className="grid gap-3 md:grid-cols-3">
              <div className="md:col-span-2">
                <div className="label">Ağaçlar ({selected.size} seçili)</div>
                <ul className="max-h-48 overflow-y-auto rounded-lg border border-stone-200 p-2 text-xs">
                  {trees.map((t) => (
                    <li key={t.tree_id}>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={selected.has(t.tree_id)}
                          onChange={(e) => {
                            const next = new Set(selected);
                            if (e.target.checked) next.add(t.tree_id);
                            else next.delete(t.tree_id);
                            setSelected(next);
                          }}
                        />
                        {treeLabel(t.tree_id)} · {label(t.harvest_day)}
                        {t.openReport && <span className="text-amber-700">· raporu var</span>}
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
              <Field label="Yeni gün">{daySelect(to, setTo, futureDays, "Yeni gün")}</Field>
            </div>
          )}
          {mode === "swap" && (
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Birinci gün">{daySelect(from, setFrom, daysWithTrees, "Birinci gün")}</Field>
              <Field label="İkinci gün">{daySelect(other, setOther, futureDays, "İkinci gün")}</Field>
            </div>
          )}

          {preview && (
            <div className="space-y-2 rounded-lg border border-stone-200 p-3 text-xs" aria-label="Önizleme">
              <div className="font-medium text-stone-700">
                Önizleme: {preview.moves.length} ağaç taşınacak
                {preview.chunks &&
                  preview.chunks.length > 1 &&
                  ` · ${preview.chunks.length} imza (50'lik işlemler)`}
              </div>
              {preview.moves.length > 0 && (
                <p className="text-stone-600">
                  {preview.moves
                    .slice(0, 12)
                    .map((m) => `${treeLabel(m.tree)}: ${label(m.from)} → ${label(m.to)}`)
                    .join(" · ")}
                  {preview.moves.length > 12 && ` · … (+${preview.moves.length - 12})`}
                </p>
              )}
              {refused.length > 0 && (
                <ul className="text-amber-800" aria-label="Taşınamayan ağaçlar">
                  {refused.map((c) => (
                    <li key={c.tree}>
                      {treeLabel(c.tree)}: {c.reason}
                    </li>
                  ))}
                </ul>
              )}
              {preview.loads.length > 0 && (
                <ul className="flex flex-wrap gap-1.5" aria-label="Sonuç yükü">
                  {preview.loads.map((l) => (
                    <li
                      key={l.day}
                      className={`rounded border px-1.5 py-0.5 tabular-nums ${l.over ? "border-red-300 bg-red-50 text-red-800" : "border-stone-200"}`}
                    >
                      {shortDay(l.day)}: {l.before} → {l.after}/{l.capacity}
                    </li>
                  ))}
                </ul>
              )}
              {preview.blocked && <p className="text-red-700">{preview.blocked}</p>}
            </div>
          )}

          <TxButton
            disabled={!preview?.chunks}
            flowId={`replan:${season.season_id}`}
            onDone={() => {
              setSelected(new Set());
              setFrom(undefined);
              setTo(undefined);
              setToEnd(undefined);
              setOther(undefined);
            }}
            steps={() => {
              if (!preview?.chunks) return null;
              const seasonId = BigInt(season.season_id);
              const all = preview.chunks;
              return all.map((chunk, i) => {
                const ids = chunk.map((m) => BigInt(m.tree));
                const days = chunk.map((m) => m.to);
                return txStep(
                  all.length > 1 ? `Yeni günler (${i + 1}/${all.length})` : "Yeni günler",
                  {
                    ...contracts.seasons,
                    functionName: "producerSetHarvestDays",
                    args: [seasonId, ids, days],
                  },
                  { alreadyDone: harvestDaysSet(contracts.seasons, seasonId, ids, days) },
                );
              });
            }}
          >
            {preview?.chunks && preview.chunks.length > 1
              ? `Günleri değiştir (${preview.moves.length} ağaç, ${preview.chunks.length} imza)`
              : `Günleri değiştir${preview?.moves.length ? ` (${preview.moves.length} ağaç, tek imza)` : ""}`}
          </TxButton>
        </>
      )}
      {trees.length === 0 && <Empty>Bu sezonda ağaç yok.</Empty>}
    </div>
  );
}
