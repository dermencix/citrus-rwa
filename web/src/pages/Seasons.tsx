import { useState } from "react";
import { Link, useParams } from "react-router";
import { useConnection } from "wagmi";

import { DecisionPanel } from "../components/DecisionPanel";
import { FeeStatusLabel, PayServiceFees } from "../components/fees";
import { TxButton } from "../components/TxButton";
import { Address, Card, Empty, QueryView, Row, StatusBadge, treeLabel, TableScroll } from "../components/ui";
import { agreementText, chargesFee, feePayable, feeStatus, feeTotals } from "../lib/agreement";
import type { S } from "../lib/api";
import { daysLeftText } from "../lib/todo";
import { useContracts } from "../lib/config";
import {
  useCrops,
  useReports,
  useSeason,
  useSeasonCapacity,
  useSeasonPlan,
  useSeasonRisk,
  useSeasonTrees,
  useSeasons,
} from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatKg, formatSim } from "../lib/units";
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
  recommended,
}: {
  season: S["SeasonOut"];
  capacity: S["CapacityDayOut"][];
  selected?: number;
  onSelect?: (day: number) => void;
  myDays: Set<number>;
  expectedLoss?: Map<number, number>; // M6.2: expected share of the fruit lost by the day
  recommended?: Map<number, number>; // M6.4: share of the trees the current recommendation puts on the day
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
            {recommended?.has(d.day) && (
              <div className="font-medium text-brand-700" title="Önerilen gün (karar desteği)">
                ★ %{Math.round(100 * (recommended.get(d.day) ?? 0))}
              </div>
            )}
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

export function SeasonDetail() {
  const seasonId = Number(useParams().id);
  const season = useSeason(seasonId);
  const risk = useSeasonRisk(seasonId);
  const { address: account } = useConnection();
  const plan = useSeasonPlan(seasonId, account?.toLowerCase());
  const [lam, setLam] = useState(0.5);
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
        const feeSeason = Boolean(s.agreement && chargesFee(s.agreement.kind));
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
                  {s.agreement && <Row label="Sözleşme">{agreementText(s.agreement)}</Row>}
                  {s.agreement && chargesFee(s.agreement.kind) && (
                    <Row label="Hizmet bedeli son günü">{formatDay(s.plan_deadline_day)}</Row>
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
                        recommended={
                          plan.data?.enabled
                            ? new Map(
                                (plan.data.splits ?? [])
                                  .find((x) => Math.abs(x.lam - lam) < 1e-9)
                                  ?.days.map((x) => [x.day, x.share]) ?? [],
                              )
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

            {s.agreement && chargesFee(s.agreement.kind) && address && (
              <ServiceFeeCard season={s} mine={mine} today={today} formatDay={formatDay} />
            )}

            <DecisionPanel
              season={s}
              plan={plan.data}
              risk={risk.data}
              capacity={capacity.data}
              mine={mine}
              canPlan={canPlan}
              lam={lam}
              setLam={setLam}
            />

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
                            {feeSeason && <th>Hizmet bedeli</th>}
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
                                {feeSeason && (
                                  <td>
                                    <FeeStatusLabel
                                      status={feeStatus(t, s, today)}
                                      payer={t.fee_payer}
                                      beneficiary={t.beneficiary}
                                      forfeitedGrams={t.forfeited_grams}
                                    />
                                  </td>
                                )}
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

/** The account's own service fees in a fixed-fee or hybrid season (M11, ADR-0013). */
function ServiceFeeCard({
  season,
  mine,
  today,
  formatDay,
}: {
  season: S["SeasonOut"];
  mine: S["TreeSeasonOut"][];
  today: number;
  formatDay: (day: number) => string;
}) {
  const owing = mine.filter((t) => BigInt(t.fee_wei) > 0n);
  if (season.state === "Open" || season.state === "Snapshotting") {
    return (
      <Card title="Hizmet bedeli">
        <p className="text-sm text-stone-500">
          Hizmet bedeli snapshot'tan sonra, plan son gününe ({formatDay(season.plan_deadline_day)}) kadar
          ödenir.
        </p>
      </Card>
    );
  }
  if (owing.length === 0) return null;
  const { unpaid, due, paid } = feeTotals(owing);
  const payable = feePayable(season, today);
  const forfeited = owing.filter((t) => t.forfeited_grams != null).length;
  return (
    <Card title="Hizmet bedeli">
      <div className="space-y-3 text-sm">
        <dl className="space-y-2">
          <Row label="Ağaç başına">{formatSim(season.agreement!.fixed_fee_wei)}</Row>
          <Row label="Ödenen">{formatSim(paid)}</Row>
          {unpaid.length > 0 && (
            <Row label="Ödenecek">
              {unpaid.length} ağaç · {formatSim(due)}
            </Row>
          )}
        </dl>
        {payable && unpaid.length > 0 && (
          <>
            <p className="text-stone-600">
              Son gün {formatDay(season.plan_deadline_day)} · {daysLeftText(season.plan_deadline_day - today)}
              . Son güne kadar ödenmeyen ağacın payı, rapor onayında üreticiye geçer.
            </p>
            <PayServiceFees seasonId={season.season_id} trees={owing} />
          </>
        )}
        {!payable && unpaid.length > 0 && forfeited < unpaid.length && (
          <p className="rounded-md bg-amber-50 p-2 text-amber-800">
            Ödeme süresi doldu: {unpaid.length - forfeited} ağacın payı, rapor onayında üreticiye geçecek.
          </p>
        )}
        {unpaid.length === 0 && <p className="text-leaf-700">Bu sezonun hizmet bedellerinin hepsi ödendi.</p>}
      </div>
    </Card>
  );
}
