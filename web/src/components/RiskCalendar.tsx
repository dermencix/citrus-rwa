/**
 * Harvest weather risk (M6.2, ADR-0005): the weekly climatology of the years before the one being
 * played, by month on the analytics page and over a lot's remaining weeks in the terminal (M8.6).
 */
import { HonestyBadge } from "./HonestyBadge";
import { Badge, Card, Empty, QueryView, TableScroll } from "./ui";
import type { S } from "../lib/api";
import { useClock, useRiskCalendar } from "../lib/queries";
import { RISK_ROWS, riskCell, stripWeeks } from "../lib/riskStrip";

const MONTHS = ["Eyl", "Eki", "Kas", "Ara", "Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu"];

/** M6.2: monthly means of the weekly climatology, years before the one being played (ADR-0005). */
export function RiskCalendar({ cal }: { cal: S["RiskCalendarOut"] }) {
  if (!cal.available) {
    return (
      <Card title="Hava riski takvimi">
        <p className="text-sm text-stone-500">
          Sentetik havada takvim yok; gerçek hava oynatan bir senaryoda (kumluca-100) görünür.
        </p>
      </Card>
    );
  }
  const weeks = cal.weeks ?? [];
  const byMonth = MONTHS.map((_, m) => weeks.filter((w) => (new Date(w.start).getUTCMonth() + 4) % 12 === m));
  const mean = (ws: typeof weeks, key: (typeof RISK_ROWS)[number]["key"]) =>
    ws.length ? ws.reduce((a, w) => a + w[key], 0) / ws.length : 0;
  return (
    <Card
      title={`Hava riski takvimi · ${cal.location}`}
      actions={
        <span className="flex flex-wrap gap-1">
          <Badge tone="amber">Klimatoloji</Badge>
          <HonestyBadge kind="unvalidated" />
        </span>
      }
    >
      <TableScroll>
        <table className="table text-xs">
          <thead>
            <tr>
              <th />
              {MONTHS.map((m) => (
                <th key={m} className="text-center">
                  {m}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {RISK_ROWS.map((row) => (
              <tr key={row.key}>
                <td className="whitespace-nowrap">{row.label}</td>
                {byMonth.map((ws, m) => {
                  const v = mean(ws, row.key);
                  return (
                    <td
                      key={m}
                      className="text-center tabular-nums"
                      style={{ backgroundColor: `rgba(217, 119, 6, ${Math.min(0.6, v)})` }}
                    >
                      {riskCell(v)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="mt-2 text-xs text-stone-500">
        {cal.reference_from}/{((cal.reference_from ?? 0) + 1) % 100}–{cal.reference_to}/
        {((cal.reference_to ?? 0) + 1) % 100} sezonlarının ortalaması (oynanan {cal.played_year}/
        {((cal.played_year ?? 0) + 1) % 100} sezonu dahil değil). Kaynak: Open-Meteo ERA5 ızgarası; vadi
        tabanındaki don bundan sert olabilir. Hasat gününe etkisi sezon sayfasındaki doğrulanmamış kural
        modelinde.
      </p>
    </Card>
  );
}

const shade = (p: number) => ({ backgroundColor: `rgba(217, 119, 6, ${Math.min(0.6, p)})` });

/** The lot's remaining weeks (M8.6): weather risk next to the chart, never on its price axis. */
export function RiskStrip({
  cal,
  today,
  expiryDay,
}: {
  cal: S["RiskCalendarOut"];
  today: number;
  expiryDay: number;
}) {
  const weeks = stripWeeks(cal, today, expiryDay);
  return (
    <div data-testid="risk-strip" className="space-y-2">
      <div className="flex flex-wrap items-center gap-1">
        <span className="label mr-1">Hasat riski · partinin kalan haftaları</span>
        <HonestyBadge kind="unvalidated" />
        <Badge tone="amber">Klimatoloji (önceki yıllar)</Badge>
      </div>
      {!cal.available ? (
        <Empty>
          Sentetik havada risk takvimi yok; gerçek hava oynatan bir senaryoda (kumluca-100) görünür.
        </Empty>
      ) : weeks.length === 0 ? (
        <Empty>Partinin kalan haftası yok.</Empty>
      ) : (
        <TableScroll>
          <table className="table text-xs">
            <thead>
              <tr>
                <th />
                {weeks.map((w) => (
                  <th key={w.offset} className="text-center" title={`Sezonun ${w.week.week + 1}. haftası`}>
                    {w.offset === 0 ? "Bu hafta" : `+${w.offset}`}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {RISK_ROWS.map((row) => (
                <tr key={row.key}>
                  <td className="whitespace-nowrap">{row.label}</td>
                  {weeks.map((w) => (
                    <td key={w.offset} className="text-center tabular-nums" style={shade(w.week[row.key])}>
                      {riskCell(w.week[row.key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <p className="text-xs text-stone-500">
        Fiyat tahmini değil: oynanan yıldan önceki yılların hava olasılıkları. Ürüne etkisi sezon sayfasındaki
        doğrulanmamış kural modelinde; botlar bunu okumaz.
      </p>
    </div>
  );
}

/** The strip for a lot, today. */
export function LotRiskStrip({ expiryDay }: { expiryDay: number }) {
  const cal = useRiskCalendar();
  const today = useClock().data?.day;
  if (today === undefined) return null;
  return (
    <QueryView query={cal}>{(c) => <RiskStrip cal={c} today={today} expiryDay={expiryDay} />}</QueryView>
  );
}
