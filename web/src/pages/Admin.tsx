import { type ChangeEvent, useState } from "react";
import { Link } from "react-router";
import { formatUnits, getAddress, isAddress } from "viem";

import { RoleGate } from "../components/RoleGate";
import { TxButton } from "../components/TxButton";
import { Badge, Card, Empty, Field, QueryView, StatusBadge, TableScroll } from "../components/ui";
import {
  AGREEMENT_KINDS,
  AGREEMENT_LABELS,
  type AgreementKind,
  BPS,
  chargesFee,
  validateAgreement,
} from "../lib/agreement";
import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { devAccountByKey, getDevAccounts } from "../lib/connectors";
import { useCrops, useFeed, useHalProducts, useSeasonTrees, useSeasons, useTrees } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatMilliSim, parseKgToGrams, parseSim, simPerKgToWeiPerGram, weiToMilliSim } from "../lib/units";
import { type TxStep, txStep } from "../lib/useTx";
import { seasonPast, treesSnapshotted } from "../lib/txChecks";
import { onChainTreesOfCrop, snapshotCandidates } from "../lib/trees";
import { SeasonStepper, useCropName } from "./Seasons";

const SNAPSHOT_BATCH = 50;
const producerAddress = () => devAccountByKey("producer")?.address ?? "";

function ClockControl() {
  const contracts = useContracts();
  const { today, formatDay } = useSimCalendar();
  const [target, setTarget] = useState("");
  const advance = (day: number): TxStep[] => [
    txStep(`Gün ${day}`, { ...contracts.clock, functionName: "advanceTo", args: [day] }),
  ];
  const typed = Number(target);
  return (
    <Card title="Simülasyon saati">
      <p className="mb-4 text-sm text-stone-600">
        Bugün: <b>{formatDay(today)}</b>. Saat yalnızca ileri gider; sezon kuralları bu güne bakar.
      </p>
      <div className="flex flex-wrap items-start gap-3">
        <TxButton variant="secondary" steps={() => advance(today + 1)}>
          +1 gün
        </TxButton>
        <TxButton variant="secondary" steps={() => advance(today + 7)}>
          +7 gün
        </TxButton>
        <input
          className="input w-28"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          placeholder="Gün"
          aria-label="Hedef gün"
        />
        <TxButton disabled={!Number.isInteger(typed) || typed <= today} steps={() => advance(typed)}>
          Bu güne git
        </TxButton>
      </div>
    </Card>
  );
}

function SeasonControl({ season }: { season: S["SeasonOut"] }) {
  const contracts = useContracts();
  const trees = useTrees();
  const recorded = useSeasonTrees(season.season_id);
  const cropName = useCropName();
  const { today, formatDay } = useSimCalendar();
  const [editing, setEditing] = useState(false);
  const id = BigInt(season.season_id);

  // Null until both lists have loaded: never snapshot from a partial list.
  const pending = snapshotCandidates(
    trees.data,
    recorded.data?.map((t) => t.tree_id),
    season.crop_id,
  );

  let action: { label: string; steps: () => TxStep[]; hint?: string; blocked?: boolean } | undefined;
  switch (season.state) {
    case "Open":
      action = {
        label: "Snapshot'ı başlat",
        hint: "Bu ürünün ağaçlarının transferi snapshot bitene kadar durur.",
        steps: () => [
          txStep("Snapshot başlat", { ...contracts.seasons, functionName: "beginSnapshot", args: [id] }),
        ],
      };
      break;
    case "Snapshotting": {
      const batches: bigint[][] = [];
      for (let i = 0; i < (pending ?? []).length; i += SNAPSHOT_BATCH) {
        batches.push((pending ?? []).slice(i, i + SNAPSHOT_BATCH).map(BigInt));
      }
      action = {
        label: "Sahipleri kaydet ve tamamla",
        blocked: pending === null,
        hint:
          pending === null
            ? "Ağaç listesi yükleniyor…"
            : `${season.snapshotted}/${season.tree_count} ağaç kaydedildi.`,
        steps: () => [
          ...batches.map((b, i) =>
            txStep(
              `Sahipler (${i + 1}/${batches.length})`,
              { ...contracts.seasons, functionName: "snapshotBatch", args: [id, b] },
              { alreadyDone: treesSnapshotted(contracts.seasons, id, b) },
            ),
          ),
          txStep(
            "Snapshot tamamla",
            { ...contracts.seasons, functionName: "finalizeSnapshot", args: [id] },
            { alreadyDone: seasonPast(contracts.seasons, id, "Snapshotting") },
          ),
        ],
      };
      break;
    }
    case "Locked": {
      const deadlinePassed = today > season.plan_deadline_day;
      const allPlanned = season.planned === season.tree_count;
      action = {
        label: "Hasadı başlat",
        blocked: !deadlinePassed || !allPlanned,
        hint: !deadlinePassed
          ? `Plan son günü (${formatDay(season.plan_deadline_day)}) geçmeli: saati ilerletin.`
          : !allPlanned
            ? `${season.tree_count - season.planned} ağacın günü yok: üretici varsayılan gün atamalı.`
            : undefined,
        steps: () => [
          txStep("Hasadı başlat", { ...contracts.seasons, functionName: "startHarvest", args: [id] }),
        ],
      };
      break;
    }
    case "Harvesting":
      action = {
        label: "Sezonu kapat",
        blocked: season.approved !== season.tree_count,
        hint: `${season.approved}/${season.tree_count} rapor onaylı.`,
        steps: () => [
          txStep("Sezonu kapat", { ...contracts.seasons, functionName: "finalizeSeason", args: [id] }),
        ],
      };
      break;
  }

  return (
    <div className="space-y-3 rounded-lg border border-stone-200 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link className="font-medium text-brand-700" to={`/seasons/${season.season_id}`}>
          Sezon #{season.season_id} · {season.label} · {cropName(season.crop_id)}
        </Link>
        <StatusBadge status={season.state} />
      </div>
      <SeasonStepper state={season.state} />
      {action && (
        <div>
          {action.hint && <p className="mb-2 text-xs text-stone-500">{action.hint}</p>}
          {/* Keyed by state so the previous step's status does not linger under the next action. */}
          <TxButton
            key={season.state}
            disabled={action.blocked}
            steps={action.steps}
            flowId={`season:${season.season_id}:${season.state}`}
          >
            {action.label}
          </TxButton>
        </div>
      )}
      {season.state === "Open" && (
        <div>
          <button type="button" className="text-xs text-brand-700" onClick={() => setEditing(!editing)}>
            {editing ? "Ayarları kapat" : "Ayarları düzenle (yalnızca snapshot'tan önce)"}
          </button>
          {editing && <SeasonConfigForm season={season} />}
        </div>
      )}
    </div>
  );
}

/** Opens a season, or with `season` changes an Open one (crop and marketing year stay). */
function SeasonConfigForm({ season }: { season?: S["SeasonOut"] }) {
  const contracts = useContracts();
  const crops = useCrops();
  const trees = useTrees();
  const [f, setF] = useState(() =>
    season
      ? {
          cropId: season.crop_id,
          marketingYear: season.marketing_year,
          locationId: season.location_id,
          producer: season.producer,
          windowStartDay: season.window_start_day,
          windowEndDay: season.window_end_day,
          planDeadlineDay: season.plan_deadline_day,
          dailyCapacity: season.daily_capacity,
          shelfLifeDays: season.shelf_life_days,
          storageClass: season.storage_class,
          beneficiaryShareBps: season.agreement?.beneficiary_share_bps ?? 7000,
          kind: (season.agreement?.kind ?? "HarvestShare") as AgreementKind,
          feeSim: season.agreement ? formatUnits(BigInt(season.agreement.fixed_fee_wei), 18) : "0",
        }
      : {
          cropId: 1,
          marketingYear: 2026,
          locationId: 7,
          producer: producerAddress(),
          windowStartDay: 90,
          windowEndDay: 120,
          planDeadlineDay: 80,
          dailyCapacity: 2,
          shelfLifeDays: 30,
          storageClass: 1,
          beneficiaryShareBps: 7000,
          kind: "HarvestShare" as AgreementKind,
          feeSim: "0",
        },
  );
  // The fee only counts for fee-bearing kinds; the contract requires 0 for a harvest share.
  let feeWei: bigint | undefined = 0n;
  if (chargesFee(f.kind)) {
    try {
      feeWei = parseSim(f.feeSim || "0");
    } catch {
      feeWei = undefined;
    }
  }
  const agreementError =
    feeWei === undefined
      ? "Geçersiz SIM tutarı"
      : validateAgreement({ kind: f.kind, bps: f.beneficiaryShareBps, feeWei });
  const setKind = (kind: AgreementKind) =>
    setF({
      ...f,
      kind,
      // A fixed fee gives the whole harvest to the beneficiary; leaving it implies a split again.
      beneficiaryShareBps:
        kind === "FixedFee" ? BPS : f.beneficiaryShareBps === BPS ? 7000 : f.beneficiaryShareBps,
    });
  const num = (key: keyof typeof f) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setF({ ...f, [key]: Number(e.target.value) });
  // The contract requires room for every tree of the crop (window days x daily capacity).
  // Only minted trees count (an owner on chain), as in the contract's treeCountByCrop.
  const cropTrees = onChainTreesOfCrop(trees.data ?? [], f.cropId).length;
  const capacity = Math.max(0, f.windowEndDay - f.windowStartDay + 1) * f.dailyCapacity;
  const valid =
    isAddress(f.producer) &&
    f.windowStartDay <= f.windowEndDay &&
    f.planDeadlineDay < f.windowStartDay &&
    f.dailyCapacity > 0 &&
    capacity >= cropTrees &&
    agreementError === null;

  return (
    <Card title={season ? "Sezon ayarları" : "Yeni sezon"}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Ürün">
          <select className="input" value={f.cropId} onChange={num("cropId")} disabled={Boolean(season)}>
            {(crops.data ?? []).map((c) => (
              <option key={c.crop_id} value={c.crop_id}>
                {c.name} · {c.variety}
              </option>
            ))}
          </select>
        </Field>
        <Field
          label="Pazarlama yılı"
          hint={`${f.marketingYear}/${String((f.marketingYear + 1) % 100).padStart(2, "0")}`}
        >
          <input
            className="input"
            type="number"
            value={f.marketingYear}
            onChange={num("marketingYear")}
            disabled={Boolean(season)}
          />
        </Field>
        <Field label="Bölge (location id)">
          <input className="input" type="number" value={f.locationId} onChange={num("locationId")} />
        </Field>
        <Field label="Üretici adresi">
          <input
            className="input font-mono text-xs"
            value={f.producer}
            onChange={(e) => setF({ ...f, producer: e.target.value })}
          />
        </Field>
        <Field label="Pencere başı (gün)">
          <input className="input" type="number" value={f.windowStartDay} onChange={num("windowStartDay")} />
        </Field>
        <Field label="Pencere sonu (gün)">
          <input className="input" type="number" value={f.windowEndDay} onChange={num("windowEndDay")} />
        </Field>
        <Field label="Plan son günü" hint="Pencere başından önce olmalı">
          <input
            className="input"
            type="number"
            value={f.planDeadlineDay}
            onChange={num("planDeadlineDay")}
          />
        </Field>
        <Field
          label="Günlük kapasite (ağaç)"
          hint={
            capacity < cropTrees
              ? `Yetersiz: pencere ${capacity} ağaç alıyor, üründe ${cropTrees} ağaç var`
              : `Pencere ${capacity} ağaç alıyor (üründe ${cropTrees} ağaç)`
          }
        >
          <input className="input" type="number" value={f.dailyCapacity} onChange={num("dailyCapacity")} />
        </Field>
        <Field label="Raf ömrü (gün)">
          <input className="input" type="number" value={f.shelfLifeDays} onChange={num("shelfLifeDays")} />
        </Field>
        <Field label="Depolama">
          <select className="input" value={f.storageClass} onChange={num("storageClass")}>
            <option value={1}>Soğuk depo</option>
            <option value={2}>Ortam sıcaklığı</option>
          </select>
        </Field>
        <Field label="Üretici sözleşmesi">
          <select className="input" value={f.kind} onChange={(e) => setKind(e.target.value as AgreementKind)}>
            {(Object.keys(AGREEMENT_KINDS) as AgreementKind[]).map((kind) => (
              <option key={kind} value={kind}>
                {AGREEMENT_LABELS[kind]}
              </option>
            ))}
          </select>
        </Field>
        <Field
          label="Hak sahibi payı (bps)"
          hint={
            agreementError ??
            `Hak sahibi %${f.beneficiaryShareBps / 100}, üretici %${100 - f.beneficiaryShareBps / 100}`
          }
        >
          <input
            className="input"
            type="number"
            value={f.beneficiaryShareBps}
            onChange={num("beneficiaryShareBps")}
            disabled={f.kind === "FixedFee"}
          />
        </Field>
        {chargesFee(f.kind) && (
          <Field
            label="Ağaç başına hizmet bedeli (SIM)"
            hint="Hak sahibi, plan son gününe kadar ağaç başına öder; ödenmeyen ağacın payı onayda üreticiye geçer"
          >
            <input
              className="input"
              value={f.feeSim}
              onChange={(e) => setF({ ...f, feeSim: e.target.value })}
            />
          </Field>
        )}
      </div>
      <div className="mt-4">
        <TxButton
          disabled={!valid}
          steps={() => {
            const cfg = {
              cropId: f.cropId,
              marketingYear: f.marketingYear,
              locationId: f.locationId,
              producer: getAddress(f.producer),
              windowStartDay: f.windowStartDay,
              windowEndDay: f.windowEndDay,
              planDeadlineDay: f.planDeadlineDay,
              dailyCapacity: f.dailyCapacity,
              shelfLifeDays: f.shelfLifeDays,
              storageClass: f.storageClass,
              agreement: {
                kind: AGREEMENT_KINDS[f.kind],
                beneficiaryShareBps: f.beneficiaryShareBps,
                fixedFeeWei: feeWei ?? 0n,
              },
            };
            return [
              season
                ? txStep("Ayarları güncelle", {
                    ...contracts.seasons,
                    functionName: "updateSeasonConfig",
                    args: [BigInt(season.season_id), cfg],
                  })
                : txStep("Sezon aç", { ...contracts.seasons, functionName: "openSeason", args: [cfg] }),
            ];
          }}
        >
          {season ? "Ayarları güncelle" : "Sezonu aç"}
        </TxButton>
      </div>
    </Card>
  );
}

function MintForms() {
  const contracts = useContracts();
  const crops = useCrops();
  const [treeId, setTreeId] = useState("");
  const [cropId, setCropId] = useState(1);
  const [treeTo, setTreeTo] = useState(producerAddress);
  const [simTo, setSimTo] = useState("");
  const [simAmount, setSimAmount] = useState("");
  const [reason, setReason] = useState("");
  let amount: bigint | undefined;
  try {
    amount = simAmount ? parseSim(simAmount) : undefined;
  } catch {
    amount = undefined;
  }
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Ağaç mint">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Ağaç id">
            <input
              className="input"
              value={treeId}
              onChange={(e) => setTreeId(e.target.value)}
              placeholder="2"
            />
          </Field>
          <Field label="Ürün">
            <select className="input" value={cropId} onChange={(e) => setCropId(Number(e.target.value))}>
              {(crops.data ?? []).map((c) => (
                <option key={c.crop_id} value={c.crop_id}>
                  {c.variety}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Alıcı">
            <input
              className="input font-mono text-xs"
              value={treeTo}
              onChange={(e) => setTreeTo(e.target.value)}
            />
          </Field>
        </div>
        <p className="mt-2 text-xs text-stone-500">
          Ağacın özellikleri (bahçe, dikim yılı) senaryo dosyasından gelir; yeni ağaçlar için scenarios/*.yaml
          güncellenmeli.
        </p>
        <div className="mt-3">
          <TxButton
            disabled={!/^\d+$/.test(treeId) || !isAddress(treeTo)}
            steps={() => [
              txStep("Ağaç mint", {
                ...contracts.trees,
                functionName: "mint",
                args: [getAddress(treeTo), BigInt(treeId), cropId],
              }),
            ]}
          >
            Mint et
          </TxButton>
        </div>
      </Card>
      <Card title="SIM mint">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Alıcı">
            <select className="input" value={simTo} onChange={(e) => setSimTo(e.target.value)}>
              <option value="">Seçin…</option>
              <option value={contracts.hal.address}>Hal bütçesi</option>
              {getDevAccounts().map((a) => (
                <option key={a.key} value={a.address}>
                  {a.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Miktar (SIM)">
            <input
              className="input"
              value={simAmount}
              onChange={(e) => setSimAmount(e.target.value)}
              placeholder="1000"
            />
          </Field>
          <Field label="Gerekçe">
            <input
              className="input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="senaryo dağıtımı"
            />
          </Field>
        </div>
        <p className="mt-2 text-xs text-stone-500">
          Her mint gerekçesiyle event olarak kaydedilir ve para arzı raporunda görünür.
        </p>
        <div className="mt-3">
          <TxButton
            disabled={!isAddress(simTo) || !amount || amount <= 0n || !reason.trim()}
            steps={() =>
              amount
                ? [
                    txStep("SIM mint", {
                      ...contracts.sim,
                      functionName: "mint",
                      args: [getAddress(simTo), amount, reason.trim()],
                    }),
                  ]
                : null
            }
          >
            Mint et
          </TxButton>
        </div>
      </Card>
    </div>
  );
}

/** PRICE_SETTER: the Hal's reference price, daily quota and slope for one crop + grade. The budget
 *  is the Hal's SIM balance: fund it with a "hal budget" SIM mint below. */
function HalConfigForm() {
  const contracts = useContracts();
  const crops = useCrops();
  const [cropId, setCropId] = useState(1);
  const [grade, setGrade] = useState(1);
  const [price, setPrice] = useState("25");
  const [limitKg, setLimitKg] = useState("100");
  const [slope, setSlope] = useState("40");
  let ref: bigint | undefined;
  let limit: bigint | undefined;
  try {
    ref = simPerKgToWeiPerGram(price);
    limit = parseKgToGrams(limitKg);
  } catch {
    ref = undefined;
  }
  const slopeBps = Math.round(Number(slope) * 100);
  const valid = Boolean(ref && limit && ref > 0n && limit > 0n) && slopeBps >= 0 && slopeBps <= 10_000;
  return (
    <Card title="Hal ayarları">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Field label="Ürün">
          <select className="input" value={cropId} onChange={(e) => setCropId(Number(e.target.value))}>
            {(crops.data ?? []).map((c) => (
              <option key={c.crop_id} value={c.crop_id}>
                {c.name} · {c.variety}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Kalite">
          <select className="input" value={grade} onChange={(e) => setGrade(Number(e.target.value))}>
            <option value={1}>A</option>
            <option value={2}>B</option>
            <option value={3}>C</option>
          </select>
        </Field>
        <Field label="Referans fiyat (SIM/kg)">
          <input className="input" value={price} onChange={(e) => setPrice(e.target.value)} />
        </Field>
        <Field label="Günlük kota (kg)">
          <input className="input" value={limitKg} onChange={(e) => setLimitKg(e.target.value)} />
        </Field>
        <Field label="Kota dolunca düşüş (%)" hint="ADR-0002 varsayılanı: 40">
          <input className="input" value={slope} onChange={(e) => setSlope(e.target.value)} />
        </Field>
      </div>
      <div className="mt-3">
        <TxButton
          disabled={!valid}
          steps={() =>
            ref && limit
              ? [
                  txStep("Hal ayarı", {
                    ...contracts.hal,
                    functionName: "configureProduct",
                    args: [cropId, grade, ref, limit, slopeBps],
                  }),
                ]
              : null
          }
        >
          Kaydet
        </TxButton>
      </div>
    </Card>
  );
}

const GRADES: Record<number, string> = { 1: "A", 2: "B", 3: "C" };

/** M5 mock oracle: what the feeder signed, whether it is fresh, and syncing the Hal to it. */
function PriceFeedCard() {
  const contracts = useContracts();
  const feed = useFeed();
  const products = useHalProducts();
  const cropName = useCropName();
  const { shortDay } = useSimCalendar();
  const [heartbeat, setHeartbeat] = useState("");
  const [deviation, setDeviation] = useState("");
  return (
    <Card title="Fiyat feed'i">
      <QueryView query={feed}>
        {(f) => {
          const halRef = new Map((products.data ?? []).map((p) => [`${p.crop_id}-${p.grade}`, p]));
          const hb = Number(heartbeat || f.heartbeat_days || 0);
          const dev = Math.round(Number(deviation || (f.max_deviation_bps ?? 0) / 100) * 100);
          const configValid = Number.isInteger(hb) && hb > 0 && dev > 0 && dev <= 10_000;
          return (
            <>
              <p className="mb-3 text-sm text-stone-600">
                Feeder hesabı fiyatı EIP-712 ile imzalar, herkes zincire iletebilir. Hal, bayat olmayan feed
                fiyatını izinsiz <code className="font-mono">syncFromFeed</code> ile referans alır. Bayatlık
                sınırı {f.heartbeat_days ?? "—"} gün, sapma sınırı %{(f.max_deviation_bps ?? 0) / 100}.
              </p>
              {f.latest.length === 0 ? (
                <Empty>
                  Henüz rapor yok. Simülasyon her hafta raporlar; elle:{" "}
                  <code className="font-mono">citrus feed publish</code>.
                </Empty>
              ) : (
                <TableScroll>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Ürün</th>
                        <th>Kalite</th>
                        <th className="text-right">Feed fiyatı</th>
                        <th>Gün</th>
                        <th>Kanıt</th>
                        <th className="text-right">Hal referansı</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {f.latest.map((x) => {
                        const product = halRef.get(`${x.crop_id}-${x.grade}`);
                        const synced = product?.ref_source_hash === x.source_hash;
                        return (
                          <tr key={`${x.crop_id}-${x.grade}`}>
                            <td>{cropName(x.crop_id)}</td>
                            <td>{GRADES[x.grade] ?? x.grade}</td>
                            <td className="text-right">
                              {formatMilliSim(weiToMilliSim(BigInt(x.price_per_gram) * 1000n))}/kg
                            </td>
                            <td>
                              {shortDay(x.day)}{" "}
                              <Badge tone={x.fresh ? "green" : "amber"}>{x.fresh ? "Güncel" : "Bayat"}</Badge>
                            </td>
                            <td title={x.source_hash}>
                              {x.evidence_kind === "halgov"
                                ? `hal.gov.tr · ${x.evidence_week}`
                                : (x.evidence_kind ?? "—")}
                              {x.admin_override && (
                                <>
                                  {" "}
                                  <Badge tone="amber">Yönetici istisnası</Badge>
                                </>
                              )}
                            </td>
                            <td className="text-right">
                              {product
                                ? `${formatMilliSim(weiToMilliSim(BigInt(product.ref_price_per_gram) * 1000n))}/kg`
                                : "Hal almıyor"}
                            </td>
                            <td className="text-right">
                              {product && !synced && x.fresh && (
                                <TxButton
                                  steps={() => [
                                    txStep("Hal'i feed'e senkronla", {
                                      ...contracts.hal,
                                      functionName: "syncFromFeed",
                                      args: [x.crop_id, x.grade],
                                    }),
                                  ]}
                                >
                                  Hal'i senkronla
                                </TxButton>
                              )}
                              {synced && <span className="text-xs text-stone-500">Senkron</span>}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </TableScroll>
              )}
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <Field label="Bayatlık sınırı (gün)">
                  <input
                    className="input"
                    placeholder={String(f.heartbeat_days ?? 14)}
                    value={heartbeat}
                    onChange={(e) => setHeartbeat(e.target.value)}
                  />
                </Field>
                <Field label="Sapma sınırı (%)">
                  <input
                    className="input"
                    placeholder={String((f.max_deviation_bps ?? 3000) / 100)}
                    value={deviation}
                    onChange={(e) => setDeviation(e.target.value)}
                  />
                </Field>
                <div className="flex items-end">
                  <TxButton
                    disabled={!configValid || (!heartbeat && !deviation)}
                    steps={() =>
                      configValid
                        ? [
                            txStep("Feed ayarı", {
                              ...contracts.feed,
                              functionName: "setConfig",
                              args: [hb, dev],
                            }),
                          ]
                        : null
                    }
                  >
                    Feed ayarını kaydet
                  </TxButton>
                </div>
              </div>
            </>
          );
        }}
      </QueryView>
    </Card>
  );
}

export function Admin() {
  const seasons = useSeasons();
  return (
    <RoleGate role="DEFAULT_ADMIN_ROLE">
      <h1>Yönetim</h1>
      <ClockControl />
      <Card title="Sezonlar">
        <QueryView query={seasons}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Açık sezon yok.</Empty>
            ) : (
              <div className="space-y-4">
                {rows
                  .filter((s) => s.state !== "Finalized")
                  .map((s) => (
                    <SeasonControl key={s.season_id} season={s} />
                  ))}
                {rows.every((s) => s.state === "Finalized") && <Empty>Bütün sezonlar kapandı.</Empty>}
              </div>
            )
          }
        </QueryView>
      </Card>
      <SeasonConfigForm />
      <HalConfigForm />
      <PriceFeedCard />
      <MintForms />
    </RoleGate>
  );
}
