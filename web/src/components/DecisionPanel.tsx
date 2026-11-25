import type { ReactNode } from "react";

import { HonestyBadge } from "./HonestyBadge";
import { TxButton } from "./TxButton";
import { LineChart } from "./charts";
import { FAMILY_LABEL, FORECAST_REASON, ForecastNote, forecastBand, milliSimPerKg } from "./forecast";
import { Badge, Card, Empty, Row, TableScroll, treeLabel } from "./ui";
import { chargesFee, feeTotals } from "../lib/agreement";
import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import {
  LAMBDAS,
  LAMBDA_LABELS,
  explain,
  lambdaIndex,
  chunks,
  planMoves,
  type Move,
  type PlanSplit,
} from "../lib/plan";
import { useForecast, useMlEvaluation, usePrices } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatMilliSim } from "../lib/units";
import { txStep } from "../lib/useTx";
import { harvestDaysSet } from "../lib/txChecks";

const GRADE_VALUE = [1, 0.8, 0.55] as const; // Hal grade factors A / B / C (scenario)
const FAN_LOOKBACK_DAYS = 84;

const simKg = (v: number) =>
  `${v.toLocaleString("tr-TR", { maximumFractionDigits: 1, minimumFractionDigits: 1 })} SIM/kg`;
const pct = (v: number) => `%${(100 * v).toFixed(0)}`;

/** API split -> the (day, share) pairs `lib/plan` works with. */
export const toSplit = (s: S["PlanSplitOut"]): PlanSplit => ({
  lam: s.lam,
  days: s.days.map((x) => [x.day, x.share]),
  mean: s.mean,
  tail: s.tail,
});

const PLAN_REASON: Record<string, string> = {
  off: "Bu sezon için hasat önerisi yok. Öneri yalnızca gerçek fiyat ve hava verisiyle oynanan, hasat riski açık senaryolarda üretilir (citrus simulate).",
  not_yet: "Öneri sezon açılınca görünür: yalnızca o güne kadar bilinen veri kullanılır.",
};

function Section({ title, children, hint }: { title: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-stone-800">{title}</h3>
        {hint && <span className="text-xs text-stone-500">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

/** M6.2: expected harvest risk by window day, from past years' weather (ADR-0005). */
export function HarvestRisk({ risk }: { risk: S["SeasonRiskOut"] }) {
  const { shortDay, formatDay } = useSimCalendar();
  const days = risk.days ?? [];
  if (!risk.enabled || days.length === 0) {
    return (
      <Empty>Bu senaryoda hasat riski kapalı: hasat günü ürün miktarını ve kaliteyi değiştirmiyor.</Empty>
    );
  }
  const p = (v: number) => Math.round(1000 * v) / 10;
  const kept = days.map((d) => ({ x: d.day, y: p(d.survival) }));
  const value = days.map((d) => ({
    x: d.day,
    y: p(d.survival * (d.p_a * GRADE_VALUE[0] + d.p_b * GRADE_VALUE[1] + d.p_c * GRADE_VALUE[2])),
  }));
  // Day-level shares over ~35 years are noisy: show a centered 7-day mean.
  const rain = days.map((d, i) => {
    const near = days.slice(Math.max(0, i - 3), i + 4);
    return { x: d.day, y: p(near.reduce((a, n) => a + n.p_rain, 0) / near.length) };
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
          Don riski en yüksek gün: {formatDay(worst.day)} (geçmiş yılların %{p(worst.p_frost)}'inde zarar
          veren don gecesi).
        </p>
      )}
    </div>
  );
}

/** Grade-B price of the crop over the last weeks and the M6.1 fan, as known today. */
function PriceFan({ cropId }: { cropId: number }) {
  const { today, shortDay } = useSimCalendar();
  const prices = usePrices();
  const forecast = useForecast(cropId);
  const observed = (prices.data?.series ?? [])
    .filter((s) => s.crop_id === cropId && s.grade === 2)
    .flatMap((s) => s.points)
    .filter((p) => p.day >= today - FAN_LOOKBACK_DAYS)
    .map((p) => ({ x: p.day, y: milliSimPerKg(p.price_per_gram) }));
  const band = forecast.data ? forecastBand(forecast.data) : undefined;
  if (observed.length === 0 && !band) {
    return <Empty>Fiyat serisi henüz yok.</Empty>;
  }
  return (
    <div>
      <LineChart
        series={[{ label: "B kalite referans fiyatı (SIM/kg)", points: observed }]}
        band={band}
        formatY={(v) => formatMilliSim(v)}
        formatX={shortDay}
      />
      {forecast.data && <ForecastNote forecast={forecast.data} />}
    </div>
  );
}

function ModelCards({ plan, risk }: { plan: S["SeasonPlanOut"]; risk?: S["SeasonRiskOut"] }) {
  const ev = useMlEvaluation();
  const e = ev.data;
  const forecast = e
    ? Object.entries(e.selected)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([h, family]) => {
          const m = e.metrics.find(
            (x) => x.family === family && x.horizon === Number(h) && x.period === "test" && x.crop === "ALL",
          );
          return `${h} hf: ${FAMILY_LABEL[family] ?? family}${m ? ` · MAE ${m.mae.toFixed(2)} · %80 kapsama ${pct(m.coverage80)}` : ""}`;
        })
    : [];
  const model = plan.model;
  return (
    <div className="grid gap-4 text-sm md:grid-cols-3">
      <div className="rounded-lg border border-stone-200 p-3">
        <div className="mb-2 font-medium">Fiyat tahmini (M6.1)</div>
        {e ? (
          <ul className="space-y-1 text-xs text-stone-600">
            {forecast.map((line) => (
              <li key={line}>{line}</li>
            ))}
            <li>
              Test dönemi: {(e.periods.test ?? []).join("–")}. ML, mevsimsel naifi kararlı biçimde yenemedi.
            </li>
          </ul>
        ) : (
          <p className="text-xs text-stone-500">{FORECAST_REASON.no_evaluation}</p>
        )}
      </div>
      <div className="rounded-lg border border-stone-200 p-3">
        <div className="mb-2 font-medium">Hasat riski (M6.2)</div>
        <ul className="space-y-1 text-xs text-stone-600">
          <li>Kural tabanlı, doğrulanmamış; ulusal rekolteyle anlamlı ilişki çıkmadı.</li>
          {risk?.enabled && (
            <li>
              Profil {risk.profile}; referans sezonlar {risk.reference_from}–{risk.reference_to}.
            </li>
          )}
          <li>ERA5 ızgarası vadi tabanındaki donu hafife alır.</li>
        </ul>
      </div>
      <div className="rounded-lg border border-stone-200 p-3">
        <div className="mb-2 font-medium">Hasat planı (M6.3)</div>
        {model ? (
          <ul className="space-y-1 text-xs text-stone-600">
            <li>
              {model.scenarios} senaryo
              {model.weather_from != null && ` · hava ${model.weather_from}–${model.weather_to}`}
              {model.price_years.length > 0 && ` · fiyat ${model.price_years.join(", ")}`}
            </li>
            <li>
              CVaR α = {model.alpha}; {model.version} ·{" "}
              <code className="font-mono" title={model.input_hash}>
                {model.input_hash.slice(0, 10)}…
              </code>
            </li>
            <li>
              Geri testte senaryo fiyat bandı gerçekleşen fiyatın yalnızca ~%46'sını kapsadı: risk olduğundan
              küçük görünür.
            </li>
          </ul>
        ) : (
          <p className="text-xs text-stone-500">Öneri yok.</p>
        )}
      </div>
    </div>
  );
}

function Tracking({ plan }: { plan: S["SeasonPlanOut"] }) {
  const { formatDay } = useSimCalendar();
  const t = plan.tracking;
  if (!t) return null;
  const rows: [string, number | null | undefined][] = [
    ...(plan.splits ?? []).map(
      (s) =>
        [
          `Öneri · ${LAMBDA_LABELS[lambdaIndex(s.lam)]} (λ = ${s.lam.toLocaleString("tr-TR")})`,
          t.splits[String(s.lam)],
        ] as [string, number],
    ),
    ["Sizin seçtiğiniz günler", t.chosen_mine],
    ["Sezondaki bütün ağaçların günleri", t.chosen_all],
    ["Pencerenin ilk günü", t.earliest],
    [`Her şeyi bilen (en iyi gün: ${formatDay(t.best_day)})`, t.best],
  ];
  return (
    <Section title="Öneri ile gerçekleşen" hint="Sezon kapandıktan sonra, gerçekleşen hava ve fiyatla">
      <TableScroll>
        <table className="table">
          <thead>
            <tr>
              <th>Politika</th>
              <th className="text-right">Gerçekleşen değer</th>
              <th className="text-right">En iyi güne göre</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, v]) => (
              <tr key={label}>
                <td>{label}</td>
                <td className="text-right">{v == null ? "—" : simKg(v)}</td>
                <td className="text-right">{v == null || t.best <= 0 ? "—" : pct(v / t.best)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="text-xs text-stone-500">
        Değer: o güne atanmış beklenen 1 kg hasadın gerçekleşen kalan payı × kalitesi × o günkü Hal referans
        fiyatı (yağış ertelemesi dahil). Tek sezonluk sonuç şans içerir; önerinin değeri birçok sezonda
        ölçülür.
      </p>
    </Section>
  );
}

function ApplySplit({
  season,
  split,
  capacity,
  mine,
}: {
  season: S["SeasonOut"];
  split: PlanSplit;
  capacity: S["CapacityDayOut"][];
  mine: S["TreeSeasonOut"][];
}) {
  const contracts = useContracts();
  const { formatDay } = useSimCalendar();
  let moves: Move[] = [];
  let error: string | null = null;
  try {
    moves = planMoves(split, capacity, mine);
  } catch {
    error = "Öneri, kalan kapasiteyle ağaçlarınıza dağıtılamadı; günleri takvimden elle seçin.";
  }
  if (error) return <p className="text-sm text-amber-800">{error}</p>;
  return (
    <div className="space-y-2">
      {moves.length === 0 ? (
        <p className="text-sm text-stone-600">Ağaçlarınız zaten önerilen günlerde.</p>
      ) : (
        <ul className="text-sm text-stone-700">
          {moves.map((m) => (
            <li key={m.tree}>
              {treeLabel(m.tree)} → {formatDay(m.to)}
              {m.from != null && <span className="text-stone-500"> (şu an {formatDay(m.from)})</span>}
            </li>
          ))}
        </ul>
      )}
      <TxButton
        disabled={moves.length === 0}
        flowId={`harvest-days:${season.season_id}`}
        steps={() =>
          // ADR-0011: one all-or-nothing transaction per MAX_BATCH trees (ascending ids).
          chunks(moves).map((part, i, all) => {
            const seasonId = BigInt(season.season_id);
            const trees = part.map((m) => BigInt(m.tree));
            const days = part.map((m) => m.to);
            return txStep(
              all.length > 1 ? `Hasat günleri (${i + 1}/${all.length})` : "Hasat günleri",
              { ...contracts.seasons, functionName: "chooseHarvestDays", args: [seasonId, trees, days] },
              { alreadyDone: harvestDaysSet(contracts.seasons, seasonId, trees, days) },
            );
          })
        }
      >
        Öneriyi uygula ({moves.length} ağaç, tek imza)
      </TxButton>
      <p className="text-xs text-stone-500">
        Önerilen paylar o anki boş kapasiteyle tam ağaca çevrilir; dolu güne düşen ağaç önerilen güne en yakın
        boş güne kayar. İmzayı siz atarsınız; öneri yalnızca seçimi doldurur.
      </p>
    </div>
  );
}

function Recommendation({
  season,
  plan,
  lam,
  setLam,
  capacity,
  mine,
  canPlan,
}: {
  season: S["SeasonOut"];
  plan: S["SeasonPlanOut"];
  lam: number;
  setLam: (lam: number) => void;
  capacity?: S["CapacityDayOut"][];
  mine: S["TreeSeasonOut"][];
  canPlan: boolean;
}) {
  const { formatDay, shortDay } = useSimCalendar();
  const splits = (plan.splits ?? []).map(toSplit);
  const split = splits.find((s) => Math.abs(s.lam - lam) < 1e-9) ?? splits[0];
  const neutral = splits.find((s) => s.lam === 0);
  const days = plan.days ?? [];
  if (!split) return <Empty>Öneri yok.</Empty>;
  const reasons = explain(days, split, neutral);
  const byDay = new Map(days.map((d) => [d.day, d]));
  const index = lambdaIndex(lam);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-4">
        <div>
          <label className="label" htmlFor="plan-lambda">
            Risk tercihi: {LAMBDA_LABELS[index]} (λ = {LAMBDAS[index]?.toLocaleString("tr-TR")})
          </label>
          <input
            id="plan-lambda"
            aria-label="Risk tercihi"
            type="range"
            min={0}
            max={LAMBDAS.length - 1}
            step={1}
            value={index}
            onChange={(e) => setLam(LAMBDAS[Number(e.target.value)] ?? 0)}
            className="w-full accent-brand-600"
          />
          <div className="flex justify-between text-xs text-stone-500">
            <span>riske kayıtsız</span>
            <span>temkinli</span>
          </div>
        </div>
        <dl className="space-y-1 text-sm">
          <Row label="Beklenen değer">{simKg(split.mean)}</Row>
          <Row label="En kötü %10 ortalaması">{simKg(split.tail)}</Row>
        </dl>
        <div>
          <div className="label">Önerilen bölme</div>
          <ul className="space-y-1 text-sm">
            {split.days.map(([d, x]) => (
              <li key={d} className="flex justify-between gap-3">
                <span>
                  {formatDay(d)} · <span className="font-medium">{pct(x)}</span>
                </span>
                <span className="text-stone-500">
                  E {simKg(byDay.get(d)?.mean ?? 0)} · kötü %10 {simKg(byDay.get(d)?.tail90 ?? 0)}
                </span>
              </li>
            ))}
          </ul>
        </div>
        {reasons.length > 0 && (
          <div>
            <div className="label">Neden</div>
            <ol className="list-decimal space-y-1 pl-5 text-sm text-stone-700">
              {reasons.map((r) => (
                <li key={r.key}>{r.text}</li>
              ))}
            </ol>
          </div>
        )}
        {canPlan && capacity && mine.length > 0 && (
          <ApplySplit season={season} split={split} capacity={capacity} mine={mine} />
        )}
      </div>
      <div>
        <div className="label">Gün başına beklenen değer ve en kötü %10 (SIM / beklenen kg)</div>
        <LineChart
          series={[
            {
              label: "Beklenen değer",
              points: days.map((d) => ({ x: d.day, y: Math.round(1000 * d.mean) })),
            },
            {
              label: "En kötü %10 ortalaması",
              points: days.map((d) => ({ x: d.day, y: Math.round(1000 * d.tail90) })),
            },
          ]}
          formatY={(v) => formatMilliSim(v)}
          formatX={shortDay}
        />
      </div>
    </div>
  );
}

/** M6.4 decision panel (ADR-0007): fan, risk, recommendation and model cards, all as of the
 * season's opening; the tracking table appears once the season is closed. */
export function DecisionPanel({
  season,
  plan,
  risk,
  capacity,
  mine,
  canPlan,
  lam,
  setLam,
}: {
  season: S["SeasonOut"];
  plan?: S["SeasonPlanOut"];
  risk?: S["SeasonRiskOut"];
  capacity?: S["CapacityDayOut"][];
  mine: S["TreeSeasonOut"][];
  canPlan: boolean;
  lam: number;
  setLam: (lam: number) => void;
}) {
  const { formatDay } = useSimCalendar();
  return (
    <Card
      title="Karar desteği"
      actions={
        <div className="flex flex-wrap gap-2">
          {plan?.source === "demo" && <Badge tone="blue">Gösterim verisi</Badge>}
          <HonestyBadge kind="unvalidated" />
        </div>
      }
    >
      <div className="space-y-6">
        <p className="rounded-lg bg-stone-50 p-3 text-sm text-stone-600">
          Karar desteğidir, garanti değildir. Öneri, sezonun açıldığı gün
          {plan?.as_of_day != null && ` (${formatDay(plan.as_of_day)}`}
          {plan?.as_of_date && `, gerçek tarih ${plan.as_of_date}`}
          {plan?.as_of_day != null && ")"} itibarıyla bilinen fiyat ve hava geçmişiyle hesaplandı. Fiyat ve
          verim simülasyonun içinde gerçek bir yılın tekrarı; kayıp kuralları doğrulanmamış.
        </p>
        <FeeLine season={season} mine={mine} formatDay={formatDay} />

        <Section title="Hasat önerisi" hint="Beklenen değer − λ · CVaR, hasat günlere bölünerek">
          {!plan || !plan.enabled ? (
            <Empty>{PLAN_REASON[plan?.reason ?? "off"] ?? PLAN_REASON.off}</Empty>
          ) : (
            <Recommendation
              season={season}
              plan={plan}
              lam={lam}
              setLam={setLam}
              capacity={capacity}
              mine={mine}
              canPlan={canPlan}
            />
          )}
        </Section>

        <div className="grid gap-6 lg:grid-cols-2">
          <Section title="Fiyat fanı" hint="1/4/8 hafta, %80 aralık, bugün itibarıyla">
            <PriceFan cropId={season.crop_id} />
          </Section>
          <Section title="Pencerede risk" hint="Geçmiş yılların havası">
            {risk ? <HarvestRisk risk={risk} /> : <Empty>Yükleniyor…</Empty>}
          </Section>
        </div>

        {plan && <Tracking plan={plan} />}

        <Section title="Model kartları">
          {plan ? <ModelCards plan={plan} risk={risk} /> : <Empty>Yükleniyor…</Empty>}
        </Section>
      </div>
    </Card>
  );
}

/** K14 (ADR-0013): the service fee is a sunk cost by the time days are chosen; shown, not optimized. */
function FeeLine({
  season,
  mine,
  formatDay,
}: {
  season: S["SeasonOut"];
  mine: S["TreeSeasonOut"][];
  formatDay: (day: number) => string;
}) {
  if (!season.agreement || !chargesFee(season.agreement.kind)) return null;
  const owing = mine.filter((t) => BigInt(t.fee_wei) > 0n);
  if (owing.length === 0) return null;
  const { unpaid } = feeTotals(owing);
  return (
    <p className="text-sm text-stone-600">
      Hizmet bedeli:{" "}
      {unpaid.length === 0
        ? "ödendi"
        : `${unpaid.length} ağaç ödenmedi · son gün ${formatDay(season.plan_deadline_day)}`}
      . Ücret batık maliyettir; önerilen günleri değiştirmez.
    </p>
  );
}
