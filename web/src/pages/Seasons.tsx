import { useState } from "react";
import { Link, useParams } from "react-router";
import { useConnection } from "wagmi";

import { TxButton } from "../components/TxButton";
import { LineChart } from "../components/charts";
import {
  Address,
  Badge,
  Card,
  Empty,
  QueryView,
  Row,
  StatusBadge,
  treeLabel,
  TableScroll,
} from "../components/ui";
import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import {
  useCrops,
  useReports,
  useSeason,
  useSeasonCapacity,
  useSeasonRisk,
  useSeasonTrees,
  useSeasons,
} from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatKg } from "../lib/units";
import { txStep } from "../lib/useTx";

export const SEASON_STEPS = ["Open", "Snapshotting", "Locked", "Harvesting", "Finalized"] as const;
const STEP_LABELS: Record<string, string> = {
  Open: "Açık",
  Snapshotting: "Snapshot",
  Locked: "Hak sahipleri kesin",
  Harvesting: "Hasat",
  Finalized: "Kapandı",
};

export function useCropName() {
  const { data } = useCrops();
  return (cropId: number) => {
    const crop = data?.find((c) => c.crop_id === cropId);
    return crop ? `${crop.name} · ${crop.variety}` : `Ürün ${cropId}`;
  };
}

export function SeasonStepper({ state }: { state: string }) {
  const current = SEASON_STEPS.indexOf(state as (typeof SEASON_STEPS)[number]);
  return (
    <ol className="flex flex-wrap items-center gap-2 text-xs">
      {SEASON_STEPS.map((step, i) => (
        <li key={step} className="flex items-center gap-2">
          <span
            className={`rounded-full px-2.5 py-1 font-medium ${
              i < current
                ? "bg-leaf-100 text-leaf-700"
                : i === current
                  ? "bg-brand-600 text-white"
                  : "bg-stone-100 text-stone-500"
            }`}
          >
            {i + 1}. {STEP_LABELS[step]}
          </span>
          {i < SEASON_STEPS.length - 1 && <span className="text-stone-300">→</span>}
        </li>
      ))}
    </ol>
  );
}

export function Seasons() {
  const seasons = useSeasons();
  const cropName = useCropName();
  return (
    <>
      <h1>Sezonlar</h1>
      <Card>
        <QueryView query={seasons}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Henüz sezon açılmadı. Yönetici, Yönetim sayfasından sezon açabilir.</Empty>
            ) : (
              <TableScroll>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Sezon</th>
                      <th>Ürün</th>
                      <th>Durum</th>
                      <th>Ağaç</th>
                      <th>Planlanan</th>
                      <th>Onaylı rapor</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((s) => (
                      <tr key={s.season_id}>
                        <td>
                          <Link className="font-medium text-brand-700" to={`/seasons/${s.season_id}`}>
                            #{s.season_id} · {s.label}
                          </Link>
                        </td>
                        <td>{cropName(s.crop_id)}</td>
                        <td>
                          <StatusBadge status={s.state} />
                        </td>
                        <td className="tabular-nums">{s.tree_count}</td>
                        <td className="tabular-nums">
                          {s.planned}/{s.tree_count}
                        </td>
                        <td className="tabular-nums">
                          {s.approved}/{s.tree_count}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroll>
            )
          }
        </QueryView>
      </Card>
    </>
  );
}

function CapacityCalendar({
  season,
  capacity,
  selected,
  onSelect,
  myDays,
  expectedLoss,
}: {
  season: S["SeasonOut"];
  capacity: S["CapacityDayOut"][];
  selected?: number;
  onSelect?: (day: number) => void;
  myDays: Set<number>;
  expectedLoss?: Map<number, number>; // M6.2: expected share of the fruit lost by the day
}) {
  const { shortDay } = useSimCalendar();
  return (
    <div className="grid grid-cols-4 gap-2 sm:grid-cols-7 lg:grid-cols-8">
      {capacity.map((d) => {
        const full = d.planned >= d.capacity;
        const isSelected = selected === d.day;
        const mine = myDays.has(d.day);
        return (
          <button
            type="button"
            key={d.day}
            disabled={!onSelect || (full && !mine)}
            onClick={() => onSelect?.(d.day)}
            className={`rounded-lg border p-2 text-left text-xs transition ${
              isSelected
                ? "border-brand-600 bg-brand-50 ring-2 ring-brand-200"
                : mine
                  ? "border-leaf-600 bg-leaf-50"
                  : full
                    ? "border-stone-200 bg-stone-100 text-stone-400"
                    : "border-stone-200 bg-white hover:border-brand-500"
            } disabled:cursor-default`}
            title={`Gün ${d.day}`}
          >
            <div className="font-medium">{shortDay(d.day)}</div>
            <div className="text-stone-500">
              {d.planned}/{d.capacity}
            </div>
            {(expectedLoss?.get(d.day) ?? 0) >= 0.01 && (
              <div className="text-amber-700" title="Beklenen kayıp (kural modeli)">
                −%{Math.round(100 * (expectedLoss?.get(d.day) ?? 0))}
              </div>
            )}
          </button>
        );
      })}
      {capacity.length === 0 && <Empty>Pencere boş.</Empty>}
      <span className="sr-only">
        Pencere {season.window_start_day}–{season.window_end_day}
      </span>
    </div>
  );
}

const GRADE_VALUE = [1, 0.8, 0.55] as const; // Hal grade factors A / B / C (scenario)

/** M6.2: expected harvest risk by window day, from past years' weather (ADR-0005). */
function HarvestRisk({ risk }: { risk: S["SeasonRiskOut"] }) {
  const { shortDay, formatDay } = useSimCalendar();
  const days = risk.days ?? [];
  if (!risk.enabled || days.length === 0) {
    return (
      <Empty>Bu senaryoda hasat riski kapalı: hasat günü ürün miktarını ve kaliteyi değiştirmiyor.</Empty>
    );
  }
  const pct = (v: number) => Math.round(1000 * v) / 10;
  const kept = days.map((d) => ({ x: d.day, y: pct(d.survival) }));
  const value = days.map((d) => ({
    x: d.day,
    y: pct(d.survival * (d.p_a * GRADE_VALUE[0] + d.p_b * GRADE_VALUE[1] + d.p_c * GRADE_VALUE[2])),
  }));
  // Day-level shares over ~35 years are noisy: show a centered 7-day mean.
  const rain = days.map((d, i) => {
    const near = days.slice(Math.max(0, i - 3), i + 4);
    return { x: d.day, y: pct(near.reduce((a, n) => a + n.p_rain, 0) / near.length) };
  });
  const worst = days.reduce((a, b) => (b.p_frost > a.p_frost ? b : a), days[0]!);
  return (
    <div className="space-y-3">
      <p className="text-sm text-stone-600">
        Beklenen değerler {risk.reference_from}/{((risk.reference_from ?? 0) + 1) % 100}–{risk.reference_to}/
        {((risk.reference_to ?? 0) + 1) % 100} sezonlarının havasıyla hesaplandı (profil: {risk.profile}).
        Oynanan yılın havası hasat raporunda belli olur. Ağaçta bekleyen meyve dona ve geç olgunlukta
        dökülmeye kaybedilir; yağışlı günde hasat ertelenir.
      </p>
      <LineChart
        series={[
          { label: "Beklenen kalan meyve (%)", points: kept },
          { label: "Kalite ağırlıklı değer (%, A=1 · B=0,8 · C=0,55)", points: value },
          { label: "Yağış nedeniyle hasat yapılamama olasılığı (%, 7 gün ort.)", points: rain },
        ]}
        formatY={(v) => `%${v}`}
        formatX={shortDay}
      />
      {worst.p_frost > 0 && (
        <p className="text-xs text-stone-500">
          Don riski en yüksek gün: {formatDay(worst.day)} (geçmiş yılların %{pct(worst.p_frost)}'inde zarar
          veren don gecesi).
        </p>
      )}
    </div>
  );
}

export function SeasonDetail() {
  const seasonId = Number(useParams().id);
  const season = useSeason(seasonId);
  const risk = useSeasonRisk(seasonId);
  const trees = useSeasonTrees(seasonId);
  const capacity = useSeasonCapacity(seasonId);
  const reports = useReports({ season: seasonId });
  const { address } = useConnection();
  const contracts = useContracts();
  const cropName = useCropName();
  const { today, formatDay } = useSimCalendar();
  const [tree, setTree] = useState<number>();
  const [day, setDay] = useState<number>();

  return (
    <QueryView query={season}>
      {(s) => {
        const mine = (trees.data ?? []).filter((t) => address && t.beneficiary === address.toLowerCase());
        const canPlan = s.state === "Locked" && today <= s.plan_deadline_day && mine.length > 0;
        const activeTree = tree ?? mine[0]?.tree_id;
        const myDays = new Set(
          mine.flatMap((t) => (t.planned && t.harvest_day != null ? [t.harvest_day] : [])),
        );
        const reportByTree = new Map((reports.data ?? []).map((r) => [r.tree_id, r]));
        return (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1>
                Sezon #{s.season_id} · {s.label}
              </h1>
              <span className="text-stone-500">{cropName(s.crop_id)}</span>
            </div>
            <SeasonStepper state={s.state} />

            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Kurallar">
                <dl className="space-y-2 text-sm">
                  <Row label="Hasat penceresi">
                    {formatDay(s.window_start_day)} – {formatDay(s.window_end_day)}
                  </Row>
                  <Row label="Gün seçimi son günü">{formatDay(s.plan_deadline_day)}</Row>
                  <Row label="Günlük kapasite">{s.daily_capacity} ağaç</Row>
                  <Row label="Raf ömrü">{s.shelf_life_days} gün (hafta sonundan)</Row>
                  <Row label="Üretici">
                    <Address value={s.producer} you={address} />
                  </Row>
                  {s.agreement && (
                    <Row label="Sözleşme">
                      Hasat paylaşımı · hak sahibi %{s.agreement.beneficiary_share_bps / 100}, üretici %
                      {100 - s.agreement.beneficiary_share_bps / 100}
                    </Row>
                  )}
                </dl>
              </Card>

              <div className="lg:col-span-2">
                <Card title="Hasat takvimi">
                  <QueryView query={capacity}>
                    {(cap) => (
                      <CapacityCalendar
                        season={s}
                        capacity={cap}
                        selected={canPlan ? day : undefined}
                        onSelect={canPlan ? setDay : undefined}
                        myDays={myDays}
                        expectedLoss={
                          risk.data?.enabled
                            ? new Map((risk.data.days ?? []).map((d) => [d.day, 1 - d.survival]))
                            : undefined
                        }
                      />
                    )}
                  </QueryView>
                  <div className="mt-4 border-t border-stone-100 pt-4">
                    {canPlan ? (
                      <div className="flex flex-wrap items-end gap-3">
                        {mine.length > 1 && (
                          <select
                            className="input w-auto"
                            value={activeTree}
                            onChange={(e) => setTree(Number(e.target.value))}
                          >
                            {mine.map((t) => (
                              <option key={t.tree_id} value={t.tree_id}>
                                {treeLabel(t.tree_id)}
                              </option>
                            ))}
                          </select>
                        )}
                        <div className="text-sm text-stone-600">
                          {day != null ? `Seçilen: ${formatDay(day)}` : "Takvimden bir gün seçin."}
                        </div>
                        <TxButton
                          disabled={day == null || activeTree == null}
                          steps={() =>
                            day != null && activeTree != null
                              ? [
                                  txStep("Hasat günü", {
                                    ...contracts.seasons,
                                    functionName: "chooseHarvestDay",
                                    args: [BigInt(s.season_id), BigInt(activeTree), day],
                                  }),
                                ]
                              : null
                          }
                        >
                          Hasat gününü kaydet
                        </TxButton>
                      </div>
                    ) : (
                      <p className="text-sm text-stone-500">
                        {mine.length === 0
                          ? "Bu sezonda hak sahibi olduğunuz ağaç yok."
                          : s.state !== "Locked"
                            ? "Hasat günü yalnızca snapshot tamamlandıktan sonra ve plan son gününe kadar seçilebilir."
                            : "Gün seçme süresi doldu; kalan ağaçlara üretici gün atar."}
                      </p>
                    )}
                  </div>
                </Card>
              </div>
            </div>

            <Card title="Hasat riski" actions={<Badge tone="amber">Doğrulanmamış kural modeli</Badge>}>
              <QueryView query={risk}>{(r) => <HarvestRisk risk={r} />}</QueryView>
            </Card>

            <Card title="Ağaçlar ve hak sahipleri">
              <QueryView query={trees}>
                {(rows) =>
                  rows.length === 0 ? (
                    <Empty>Snapshot henüz alınmadı.</Empty>
                  ) : (
                    <TableScroll>
                      <table className="table">
                        <thead>
                          <tr>
                            <th>Ağaç</th>
                            <th>Hak sahibi</th>
                            <th>Hasat günü</th>
                            <th>Rapor</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map((t) => {
                            const report = reportByTree.get(t.tree_id);
                            return (
                              <tr key={t.tree_id}>
                                <td>
                                  <Link className="text-brand-700" to={`/trees/${t.tree_id}`}>
                                    {treeLabel(t.tree_id)}
                                  </Link>
                                </td>
                                <td>
                                  <Address value={t.beneficiary} you={address} />
                                </td>
                                <td>{t.planned && t.harvest_day != null ? formatDay(t.harvest_day) : "—"}</td>
                                <td>
                                  {report ? (
                                    <span className="flex items-center gap-2">
                                      <StatusBadge status={report.status} /> {formatKg(report.grams)}
                                    </span>
                                  ) : (
                                    "—"
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </TableScroll>
                  )
                }
              </QueryView>
            </Card>
          </>
        );
      }}
    </QueryView>
  );
}
