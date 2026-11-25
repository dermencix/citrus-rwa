import { Link } from "react-router";
import { useConnection } from "wagmi";

import { TodoPanel } from "../components/Todo";
import { PayServiceFees } from "../components/fees";
import { ClaimAll, ClaimButton, ListForSale, SellerControls, SellToHal } from "../components/actions";
import {
  Badge,
  Card,
  Empty,
  Kg,
  QueryView,
  Sim,
  Stat,
  StatusBadge,
  treeLabel,
  TableScroll,
} from "../components/ui";
import { devAccountFor } from "../lib/connectors";
import { splitClaimables } from "../lib/claims";
import { useLots, usePortfolio, useServiceFees } from "../lib/queries";
import { daysLeftText } from "../lib/todo";
import { formatKg, formatSim, formatSimPerKg } from "../lib/units";
import { useSimCalendar } from "../lib/time";

export function Dashboard() {
  const { address } = useConnection();
  const portfolio = usePortfolio(address);
  const lots = useLots();
  const lotExpiry = new Map((lots.data ?? []).map((l) => [l.lot_id, l.expiry_day]));
  const { formatDay, today, ready: clockReady } = useSimCalendar();

  if (!address) {
    return (
      <Card title="Citrus'a hoş geldiniz">
        <p className="text-sm text-stone-600">
          Sağ üstten bir hesap seçin. Yerel ağda her rol için hazır bir hesap var: yönetici sezonları ve saati
          yönetir, üretici hasat raporu verir, denetçi onaylar; Ayşe, Mehmet ve Alıcı ağaç ve ürün alıp satar.
        </p>
      </Card>
    );
  }

  const who = devAccountFor(address);
  return (
    <>
      <h1>{who ? `${who.label} · Panel` : "Panel"}</h1>
      <div className="mb-6">
        <TodoPanel />
      </div>
      <QueryView query={portfolio}>
        {(p) => {
          const lotGrams = p.lots.reduce((sum, l) => sum + l.balance, 0);
          // One rule for the total, "Hepsini al" and every single claim button (lib/claims.ts).
          const claims = splitClaimables(
            p.claimables,
            (lotId) => lotExpiry.get(lotId),
            clockReady ? today : undefined,
          );
          const blockedReason = (lotId: number): string | undefined => {
            if (claims.claimable.some((c) => c.lot_id === lotId)) return undefined;
            const expiry = lotExpiry.get(lotId);
            return claims.expired.some((c) => c.lot_id === lotId) && expiry !== undefined
              ? `Süresi doldu (son gün ${formatDay(expiry)}), talep edilemez.`
              : "Parti bilgisi yükleniyor…";
          };
          const claimCard = (c: (typeof p.claimables)[number]) => (
            <div key={c.lot_id} className="rounded-lg border border-stone-200 p-4">
              <div className="mb-2 text-sm">
                <Link className="font-medium text-brand-700" to={`/lots/${c.lot_id}`}>
                  Parti #{c.lot_id}
                </Link>{" "}
                · {formatKg(c.claimable)}
              </div>
              <ClaimButton lotId={c.lot_id} grams={c.claimable} blockedReason={blockedReason(c.lot_id)} />
            </div>
          );
          return (
            <>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Stat label="SIM bakiyesi" value={<Sim wei={p.sim_balance} />} />
                <Stat label="Ağaçlar" value={p.trees.length} />
                <Stat label="Elimdeki ürün" value={<Kg grams={lotGrams} />} hint={`${p.lots.length} parti`} />
                <Stat
                  label="Talep edilebilir"
                  value={<Kg grams={claims.claimableGrams} />}
                  hint={
                    claims.expired.length > 0
                      ? `Onaylı hasattan payınız · süresi dolan ${formatKg(claims.expiredGrams)} sayılmadı`
                      : "Onaylı hasattan payınız"
                  }
                />
              </div>

              {p.claimables.length > 0 && (
                <div id="talep" className="scroll-mt-20">
                  <Card title="Talep edilebilir ürünler">
                    <p className="mb-4 text-sm text-stone-600">
                      Hasat onaylandı ama ürün tokenları henüz basılmadı. Talep ettiğinizde seçtiğiniz adrese
                      gönderilir.
                    </p>
                    {claims.claimable.length > 1 && (
                      <div className="mb-4">
                        <ClaimAll lots={claims.claimable} />
                      </div>
                    )}
                    {[...claims.claimable, ...claims.unknown].length > 0 && (
                      <div className="grid gap-4 md:grid-cols-2">
                        {[...claims.claimable, ...claims.unknown].map(claimCard)}
                      </div>
                    )}
                    {claims.expired.length > 0 && (
                      <div className="mt-6" data-testid="expired-claims">
                        <h3 className="mb-1 text-sm font-medium text-stone-700">Süresi dolan paylar</h3>
                        <p className="mb-3 text-xs text-stone-500">
                          Partinin raf ömrü bitti: zincir bu payı artık basmaz, toplamda da sayılmaz.
                        </p>
                        <div className="grid gap-4 md:grid-cols-2">{claims.expired.map(claimCard)}</div>
                      </div>
                    )}
                  </Card>
                </div>
              )}

              <div className="grid gap-6 lg:grid-cols-2">
                <Card title="Ürünlerim">
                  {p.lots.length === 0 ? (
                    <Empty>Henüz ürününüz yok.</Empty>
                  ) : (
                    <div className="space-y-4">
                      {p.lots.map((l) => (
                        <details key={l.lot_id} className="rounded-lg border border-stone-200 p-3">
                          <summary className="flex cursor-pointer items-center justify-between gap-2 text-sm">
                            <span>
                              <Link className="font-medium text-brand-700" to={`/lots/${l.lot_id}`}>
                                Parti #{l.lot_id}
                              </Link>{" "}
                              · <Kg grams={l.balance} />
                            </span>
                            <StatusBadge status={l.status} />
                          </summary>
                          {l.status === "Active" && (
                            <div className="mt-3 grid gap-4 sm:grid-cols-2">
                              <div>
                                <div className="label">Pazarda sat</div>
                                <ListForSale assetType="Harvest" tokenId={l.lot_id} maxGrams={l.balance} />
                              </div>
                              <div>
                                <div className="label">Hal&apos;e sat</div>
                                <SellToHal lotId={l.lot_id} maxGrams={l.balance} />
                              </div>
                            </div>
                          )}
                        </details>
                      ))}
                    </div>
                  )}
                </Card>

                <ServiceFeesCard address={address} />

                <Card title="Ağaçlarım ve sezon haklarım">
                  {p.trees.length === 0 && p.beneficiary_of.length === 0 ? (
                    <Empty>
                      Ağacınız yok.{" "}
                      <Link className="text-brand-700" to="/market">
                        Pazara göz atın.
                      </Link>
                    </Empty>
                  ) : (
                    <ul className="space-y-2 text-sm">
                      {p.trees.map((id) => (
                        <li key={`t${id}`}>
                          <Link className="font-medium text-brand-700" to={`/trees/${id}`}>
                            {treeLabel(id)}
                          </Link>{" "}
                          <span className="text-stone-500">· sahibi sizsiniz</span>
                        </li>
                      ))}
                      {p.beneficiary_of.map((ts) => (
                        <li key={`s${ts.season_id}-${ts.tree_id}`}>
                          <Link className="text-brand-700" to={`/seasons/${ts.season_id}`}>
                            Sezon #{ts.season_id}
                          </Link>{" "}
                          · {treeLabel(ts.tree_id)} hak sahibi ·{" "}
                          {ts.planned && ts.harvest_day != null ? (
                            <span>hasat {formatDay(ts.harvest_day)}</span>
                          ) : (
                            <span className="text-amber-700">hasat günü seçilmedi</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
              </div>

              {p.listings.length > 0 && (
                <Card title="Aktif ilanlarım">
                  <TableScroll>
                    <table className="table">
                      <thead>
                        <tr>
                          <th>İlan</th>
                          <th>Varlık</th>
                          <th>Kalan</th>
                          <th>Fiyat</th>
                          <th>Son gün</th>
                        </tr>
                      </thead>
                      <tbody>
                        {p.listings.map((l) => (
                          <tr key={l.listing_id}>
                            <td>#{l.listing_id}</td>
                            <td>
                              {l.asset_type === "Tree" ? treeLabel(l.token_id) : `Parti #${l.token_id}`}
                            </td>
                            <td>{l.asset_type === "Tree" ? "1 ağaç" : <Kg grams={l.remaining} />}</td>
                            <td>
                              {l.asset_type === "Tree" ? (
                                <Sim wei={l.price_per_unit} />
                              ) : (
                                formatSimPerKg(l.price_per_unit)
                              )}
                            </td>
                            <td>
                              {l.valid_until_day == null ? "Süresiz" : formatDay(l.valid_until_day)}
                              {!l.alive && (
                                <div title="Süresi doldu, toplu iptal edildi veya ağaç el değiştirdi; bir daha alınamaz">
                                  <Badge tone="amber">Geçersiz</Badge>
                                </div>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </TableScroll>
                  <div className="mt-4 space-y-2">
                    <p className="text-xs text-stone-500">
                      İlan, iptal edene, son gününe, ağaç el değiştirene veya toplu iptale kadar geçerlidir.
                      Pazar onayını kaldırmak tek başına ilanları bitirmez: onay yeniden verilince eski
                      ilanlar tekrar alınabilir. Bu yüzden onayı kaldırırken ilanları da iptal edin.
                    </p>
                    <SellerControls />
                  </div>
                </Card>
              )}
            </>
          );
        }}
      </QueryView>
    </>
  );
}

/**
 * M11 (K11): service fees of fixed-fee and hybrid seasons, apart from the positions' P/L (a fee is a
 * season cost, not the cost of a lot). Shown only when the account has fee-bearing trees.
 */
function ServiceFeesCard({ address }: { address: string | undefined }) {
  const fees = useServiceFees(address);
  const { formatDay } = useSimCalendar();
  const seasons = fees.data ?? [];
  if (seasons.length === 0) return null;
  const paid = seasons.reduce((sum, s) => sum + BigInt(s.paid_wei), 0n);
  return (
    <Card title="Hizmet bedellerim">
      <ul className="space-y-3 text-sm">
        {seasons.map((s) => {
          const forfeited = s.trees.filter((t) => t.forfeited_grams != null);
          const unpaid = s.trees.filter((t) => BigInt(t.fee_due_wei) > 0n);
          return (
            <li key={s.season_id} className="space-y-1">
              <div>
                <Link className="font-medium text-brand-700" to={`/seasons/${s.season_id}`}>
                  Sezon #{s.season_id} · {s.label}
                </Link>{" "}
                <span className="text-stone-500">· ağaç başına {formatSim(s.fee_wei)}</span>
              </div>
              <div className="text-stone-600">
                Ödenen {formatSim(s.paid_wei)}
                {unpaid.length > 0 && ` · ödenecek ${unpaid.length} ağaç, ${formatSim(s.due_wei)}`}
                {forfeited.length > 0 && (
                  <span className="text-red-700">
                    {" "}
                    · {forfeited.length} ağacın payı üreticiye geçti (
                    {formatKg(forfeited.reduce((sum, t) => sum + (t.forfeited_grams ?? 0), 0))})
                  </span>
                )}
              </div>
              {s.payable && unpaid.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs text-stone-500">
                    Son gün {formatDay(s.plan_deadline_day)} · {daysLeftText(s.days_left)}
                  </div>
                  <PayServiceFees
                    seasonId={s.season_id}
                    trees={s.trees.map((t) => ({
                      tree_id: t.tree_id,
                      fee_wei: s.fee_wei,
                      fee_due_wei: t.fee_due_wei,
                      fee_paid: t.fee_payer != null,
                    }))}
                  />
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-3 border-t border-stone-100 pt-3 text-sm">
        Sözleşme ücretleri · toplam ödenen <strong>{formatSim(paid)}</strong>
      </p>
    </Card>
  );
}
