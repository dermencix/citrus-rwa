import { Link, useParams } from "react-router";
import { useConnection } from "wagmi";

import { BuyListing, ListForSale } from "../components/actions";
import { Address, Badge, Card, Empty, QueryView, Row, Sim, TableScroll } from "../components/ui";
import { useFarmOperations, useListings, useTree, useTrees } from "../lib/queries";
import { formatSim } from "../lib/units";
import { useSimCalendar } from "../lib/time";

const OPERATION_LABELS: Record<string, string> = {
  irrigation: "Sulama",
  fertilization: "Gübreleme",
  spraying: "İlaçlama",
  pruning: "Budama",
  inspection: "Kontrol",
  other: "Diğer",
};

export function Trees() {
  const trees = useTrees();
  const listings = useListings(true);
  const { address } = useConnection();
  return (
    <>
      <h1>Ağaçlar</h1>
      <Card>
        <QueryView query={trees}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Henüz ağaç yok.</Empty>
            ) : (
              <TableScroll>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Ağaç</th>
                      <th>Ürün</th>
                      <th>Sahip</th>
                      <th>Durum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((t) => {
                      const forSale = listings.data?.find(
                        (l) => l.asset_type === "Tree" && l.token_id === t.tree_id,
                      );
                      return (
                        <tr key={t.tree_id}>
                          <td>
                            <Link className="font-medium text-brand-700" to={`/trees/${t.tree_id}`}>
                              {t.label}
                            </Link>
                          </td>
                          <td>{t.crop ? `${t.crop.name} · ${t.crop.variety}` : "—"}</td>
                          <td>{t.owner ? <Address value={t.owner} you={address} /> : "—"}</td>
                          <td className="space-x-1">
                            {forSale && (
                              <Badge tone="brand">Satışta · {formatSim(forSale.price_per_unit, 0)}</Badge>
                            )}
                            {t.transfers_frozen && <Badge tone="amber">Snapshot sürüyor</Badge>}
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
}

export function TreeDetail() {
  const treeId = Number(useParams().id);
  const tree = useTree(treeId);
  const ops = useFarmOperations(treeId);
  const listings = useListings(true);
  const { address } = useConnection();
  const { formatDay } = useSimCalendar();

  return (
    <QueryView query={tree}>
      {(t) => {
        const isOwner = Boolean(address && t.owner && t.owner === address.toLowerCase());
        const treeListings = (listings.data ?? []).filter(
          (l) => l.asset_type === "Tree" && l.token_id === t.tree_id,
        );
        return (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1>{t.label}</h1>
              {t.crop && <Badge tone="brand">{`${t.crop.name} · ${t.crop.variety}`}</Badge>}
              {t.transfers_frozen && <Badge tone="amber">Snapshot sürüyor: transfer kapalı</Badge>}
            </div>

            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Bilgiler">
                <dl className="space-y-2 text-sm">
                  <Row label="Sahip">{t.owner ? <Address value={t.owner} you={address} /> : "—"}</Row>
                  <Row label="Dikim yılı">{t.planting_year ?? "—"}</Row>
                  <Row label="Tahmini verim">
                    {t.expected_yield_kg != null ? `${t.expected_yield_kg} kg/yıl` : "—"}
                  </Row>
                  <Row label="Bahçe">#{t.orchard_id ?? "—"}</Row>
                </dl>
                <p className="mt-4 text-xs text-stone-500">
                  NFT gerçek mülkiyet vermez. Sezon hakkı snapshot anındaki sahibe aittir; sonradan satış o
                  sezonu değiştirmez.
                </p>
              </Card>

              <Card title="Sezon hakları">
                {t.seasons.length === 0 ? (
                  <Empty>Henüz snapshot alınmış bir sezon yok.</Empty>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {t.seasons.map((s) => (
                      <li key={s.season_id}>
                        <Link className="font-medium text-brand-700" to={`/seasons/${s.season_id}`}>
                          Sezon #{s.season_id}
                        </Link>{" "}
                        · <Address value={s.beneficiary} you={address} />
                        <div className="text-xs text-stone-500">
                          {s.planned && s.harvest_day != null
                            ? formatDay(s.harvest_day)
                            : "Hasat günü seçilmedi"}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>

              <Card title="Alım-satım">
                {treeListings.length > 0 ? (
                  treeListings.map((l) => (
                    <div key={l.listing_id} className="space-y-2">
                      <div className="text-sm">
                        İlan #{l.listing_id} · <Sim wei={l.price_per_unit} />
                      </div>
                      {l.fillable_amount === 0 && !isOwner && (
                        <p className="text-xs text-amber-700">
                          Şu an satın alınamıyor (satıcı onayı yok veya snapshot sürüyor)
                        </p>
                      )}
                      <BuyListing listing={l} />
                    </div>
                  ))
                ) : isOwner ? (
                  <ListForSale assetType="Tree" tokenId={t.tree_id} />
                ) : (
                  <Empty>Satışta değil.</Empty>
                )}
              </Card>
            </div>

            <Card title="Bakım kayıtları">
              <QueryView query={ops}>
                {(rows) =>
                  rows.length === 0 ? (
                    <Empty>Kayıt yok.</Empty>
                  ) : (
                    <TableScroll>
                      <table className="table">
                        <thead>
                          <tr>
                            <th>Gün</th>
                            <th>İşlem</th>
                            <th>Miktar</th>
                            <th>Maliyet</th>
                            <th>Not</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map((op) => (
                            <tr key={op.id}>
                              <td>{formatDay(op.day)}</td>
                              <td>{OPERATION_LABELS[op.operation_type] ?? op.operation_type}</td>
                              <td>{op.quantity ?? "—"}</td>
                              <td>
                                <Sim wei={op.cost_wei} />
                              </td>
                              <td className="text-stone-600">{op.notes ?? ""}</td>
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
      }}
    </QueryView>
  );
}

export { OPERATION_LABELS };
