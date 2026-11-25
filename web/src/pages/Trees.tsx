import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useConnection } from "wagmi";

import { BuyListing, ListForSale } from "../components/actions";
import { Legend, seriesColor } from "../components/charts";
import { FeeStatusLabel } from "../components/fees";
import { HistoryCard } from "../components/history";
import { Address, Badge, Card, Empty, QueryView, Row, Sim, TableScroll } from "../components/ui";
import { TreeValuation, TreeValueCell } from "../components/valuation";
import type { S } from "../lib/api";
import { devAccountByKey } from "../lib/connectors";
import {
  ALIVE,
  useFarmOperations,
  useListings,
  useSeasons,
  useTree,
  useTreeValues,
  useTrees,
} from "../lib/queries";
import { feeStatus } from "../lib/agreement";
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

// Ownership, not crop, drives color: a grid puts every tile next to every other, and only the first
// three palette slots stay distinguishable in that case (dataviz all-pairs cap). Crop is a filter.
const OWNER_GROUPS = [
  { key: "mine", label: "Sizin" },
  { key: "producer", label: "Üreticide" },
  { key: "others", label: "Diğer sahipler" },
] as const;

function OrchardGrid({ trees, address }: { trees: S["TreeOut"][]; address?: string }) {
  const navigate = useNavigate();
  const [crop, setCrop] = useState<number>(0);
  const producer = devAccountByKey("producer")?.address.toLowerCase();
  const crops = [
    ...new Map(trees.flatMap((t) => (t.crop ? [[t.crop.crop_id, t.crop] as const] : []))).values(),
  ];
  const shown = trees.filter((t) => crop === 0 || t.crop?.crop_id === crop);
  const groupOf = (owner: string | null) =>
    owner && address && owner === address.toLowerCase() ? 0 : owner === producer ? 1 : 2;
  const counts = OWNER_GROUPS.map((_, i) => shown.filter((t) => groupOf(t.owner) === i).length);
  return (
    <Card
      title="Bahçe"
      actions={
        <select className="input w-auto" value={crop} onChange={(e) => setCrop(Number(e.target.value))}>
          <option value={0}>Bütün ürünler ({trees.length})</option>
          {crops.map((c) => (
            <option key={c.crop_id} value={c.crop_id}>
              {c.name} · {c.variety}
            </option>
          ))}
        </select>
      }
    >
      <Legend
        items={OWNER_GROUPS.map((g, i) => ({ label: `${g.label} (${counts[i]})`, color: seriesColor(i) }))}
      />
      <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(2.25rem,1fr))] gap-1">
        {shown.map((t) => (
          <button
            key={t.tree_id}
            type="button"
            onClick={() => navigate(`/trees/${t.tree_id}`)}
            title={`${t.label} · ${t.crop ? `${t.crop.name} ${t.crop.variety}` : ""} · ${OWNER_GROUPS[groupOf(t.owner)]?.label}`}
            className="aspect-square rounded-md text-[10px] font-medium text-white tabular-nums ring-brand-500 hover:ring-2"
            style={{ background: seriesColor(groupOf(t.owner)) }}
          >
            {t.tree_id}
          </button>
        ))}
      </div>
    </Card>
  );
}

export function Trees() {
  const trees = useTrees();
  const listings = useListings({ status: ALIVE, asset_type: "Tree" });
  const values = useTreeValues();
  const { address } = useConnection();
  const valueOf = new Map((values.data?.trees ?? []).map((v) => [v.tree_id, v]));
  const valued = Boolean(values.data?.enabled);
  return (
    <>
      <h1>Ağaçlar</h1>
      {trees.data && trees.data.length > 0 && <OrchardGrid trees={trees.data} address={address} />}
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
                      {valued && <th>Tahmini değer</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((t) => {
                      const forSale = listings.data?.find((l) => l.token_id === t.tree_id);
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
                          {valued && (
                            <td>
                              <TreeValueCell tree={valueOf.get(t.tree_id)} price={forSale?.price_per_unit} />
                            </td>
                          )}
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
  const listings = useListings({ status: ALIVE, asset_type: "Tree", token: treeId });
  const { address } = useConnection();
  const { formatDay, today } = useSimCalendar();
  const seasons = useSeasons();
  const seasonById = new Map((seasons.data ?? []).map((s) => [s.season_id, s]));

  return (
    <QueryView query={tree}>
      {(t) => {
        const isOwner = Boolean(address && t.owner && t.owner === address.toLowerCase());
        const treeListings = listings.data ?? [];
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
                        {BigInt(s.fee_wei) > 0n && seasonById.get(s.season_id) && (
                          <div className="mt-1 text-xs">
                            Hizmet bedeli <Sim wei={s.fee_wei} />:{" "}
                            <FeeStatusLabel
                              status={feeStatus(s, seasonById.get(s.season_id)!, today)}
                              payer={s.fee_payer}
                              beneficiary={s.beneficiary}
                              forfeitedGrams={s.forfeited_grams}
                            />
                          </div>
                        )}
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

            <TreeValuation treeId={t.tree_id} />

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

            <HistoryCard kind="tree" id={t.tree_id} />
          </>
        );
      }}
    </QueryView>
  );
}

export { OPERATION_LABELS };
