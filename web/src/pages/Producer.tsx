import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Hex } from "viem";

import { useConnection } from "wagmi";

import { ApiSessionNotice } from "../components/ApiSession";
import { Replan } from "../components/Replan";
import { RoleGate } from "../components/RoleGate";
import { TxButton } from "../components/TxButton";
import { Card, Empty, Field, QueryView, treeLabel } from "../components/ui";
import { type S, api, unwrap } from "../lib/api";
import { useApiSession } from "../lib/apiSession";
import { useContracts } from "../lib/config";
import { useReports, useSeasonCapacity, useSeasonTrees, useSeasons, useTrees } from "../lib/queries";
import { chunks } from "../lib/plan";
import { useSimCalendar } from "../lib/time";
import { parseKgToGrams, parseSim } from "../lib/units";
import { txStep } from "../lib/useTx";
import { harvestDaysSet } from "../lib/txChecks";
import { useCropName } from "./Seasons";
import { OPERATION_LABELS } from "./Trees";

function ReportForm({ season, tree }: { season: S["SeasonOut"]; tree: S["TreeSeasonOut"] }) {
  const contracts = useContracts();
  const session = useApiSession();
  const [kg, setKg] = useState("");
  const [grade, setGrade] = useState(1);
  const [slip, setSlip] = useState("");
  const [notes, setNotes] = useState("");
  let grams: bigint | undefined;
  try {
    grams = kg ? parseKgToGrams(kg) : undefined;
  } catch {
    grams = undefined;
  }
  return (
    <div className="grid gap-3 rounded-lg border border-stone-200 p-4 md:grid-cols-5">
      <div className="md:col-span-5 text-sm font-medium">
        {treeLabel(tree.tree_id)}{" "}
        <span className="font-normal text-stone-500">· sezon #{season.season_id}</span>
      </div>
      <Field label="Gerçekleşen (kg)">
        <input className="input" value={kg} onChange={(e) => setKg(e.target.value)} placeholder="73,47" />
      </Field>
      <Field label="Kalite">
        <select className="input" value={grade} onChange={(e) => setGrade(Number(e.target.value))}>
          <option value={1}>A</option>
          <option value={2}>B</option>
          <option value={3}>C</option>
        </select>
      </Field>
      <Field label="Tartım fişi no">
        <input
          className="input"
          value={slip}
          onChange={(e) => setSlip(e.target.value)}
          placeholder="K-2026-001"
        />
      </Field>
      <Field label="Not">
        <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
      <div className="flex items-end">
        <TxButton
          disabled={grams === undefined || !session.ready}
          steps={async () => {
            if (grams === undefined) return null;
            // The evidence is written under the session: it must be the selected wallet's.
            await session.ensure();
            // The full document lives off-chain; only its hash goes on chain.
            const evidence = await api.POST("/report-evidence", {
              body: {
                season_id: season.season_id,
                tree_id: tree.tree_id,
                grams: Number(grams),
                grade,
                document: { slip, notes },
              },
            });
            if (evidence.response.status === 401) throw new Error("Önce giriş yapın (SIWE)");
            const { report_hash } = await unwrap(Promise.resolve(evidence));
            return [
              txStep("Rapor", {
                ...contracts.seasons,
                functionName: "submitReport",
                args: [BigInt(season.season_id), BigInt(tree.tree_id), grams, grade, report_hash as Hex],
              }),
            ];
          }}
        >
          Raporu gönder
        </TxButton>
      </div>
    </div>
  );
}

function HarvestReports({ season }: { season: S["SeasonOut"] }) {
  const trees = useSeasonTrees(season.season_id);
  const reports = useReports({ season: season.season_id });
  const { today, formatDay } = useSimCalendar();
  const open = new Set(
    (reports.data ?? [])
      .filter((r) => r.status === "Pending" || r.status === "Approved")
      .map((r) => r.tree_id),
  );
  const due = (trees.data ?? []).filter((t) => !open.has(t.tree_id));
  const ready = due.filter((t) => t.harvest_day != null && t.harvest_day <= today);
  const later = due.filter((t) => t.harvest_day != null && t.harvest_day > today);
  return (
    <div className="space-y-3">
      {ready.map((t) => (
        <ReportForm key={t.tree_id} season={season} tree={t} />
      ))}
      {later.length > 0 && (
        <p className="text-xs text-stone-500">
          Hasat günü gelmemiş:{" "}
          {later.map((t) => `${treeLabel(t.tree_id)} (${formatDay(t.harvest_day ?? 0)})`).join(", ")}
        </p>
      )}
      {due.length === 0 && <Empty>Bu sezonda raporlanacak ağaç kalmadı.</Empty>}
    </div>
  );
}

function DefaultDays({ season }: { season: S["SeasonOut"] }) {
  const contracts = useContracts();
  const trees = useSeasonTrees(season.season_id);
  const capacity = useSeasonCapacity(season.season_id);
  const { today, formatDay } = useSimCalendar();
  const [choice, setChoice] = useState<Record<number, number>>({});
  // The contract only accepts today or later (DayInPast).
  const free = (capacity.data ?? []).filter((d) => d.planned < d.capacity && d.day >= today);
  const unplanned = (trees.data ?? []).filter((t) => !t.planned);
  if (unplanned.length === 0) return <Empty>Bütün ağaçların hasat günü belli.</Empty>;
  // ADR-0002 default: the first day with capacity left, from today on, tree by tree (ascending ids).
  const left = new Map(free.map((d) => [d.day, d.capacity - d.planned]));
  const defaults: { tree: number; day: number }[] = [];
  for (const t of [...unplanned].sort((a, b) => a.tree_id - b.tree_id)) {
    const day = free.find((d) => (left.get(d.day) ?? 0) > 0)?.day;
    if (day === undefined) break;
    left.set(day, left.get(day)! - 1);
    defaults.push({ tree: t.tree_id, day });
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-stone-200 p-3">
        <span className="text-sm text-stone-600">
          {defaults.length < unplanned.length
            ? `Boş kapasite ${defaults.length} ağaca yetiyor (${unplanned.length} ağacın günü yok).`
            : `${unplanned.length} ağacın her birini kapasitesi olan ilk güne ata.`}
        </span>
        <TxButton
          disabled={defaults.length === 0}
          flowId={`default-days:${season.season_id}`}
          steps={() =>
            chunks(defaults).map((part, i, all) => {
              const seasonId = BigInt(season.season_id);
              const trees = part.map((d) => BigInt(d.tree));
              const days = part.map((d) => d.day);
              return txStep(
                all.length > 1 ? `Varsayılan günler (${i + 1}/${all.length})` : "Varsayılan günler",
                {
                  ...contracts.seasons,
                  functionName: "producerSetHarvestDays",
                  args: [seasonId, trees, days],
                },
                { alreadyDone: harvestDaysSet(contracts.seasons, seasonId, trees, days) },
              );
            })
          }
        >
          Hepsine varsayılan gün ata
        </TxButton>
      </div>
      {unplanned.map((t) => {
        const day = choice[t.tree_id] ?? free[0]?.day;
        return (
          <div key={t.tree_id} className="flex flex-wrap items-start gap-3">
            <span className="pt-2 text-sm font-medium">{treeLabel(t.tree_id)}</span>
            <select
              className="input w-auto"
              value={day}
              onChange={(e) => setChoice({ ...choice, [t.tree_id]: Number(e.target.value) })}
            >
              {free.map((d) => (
                <option key={d.day} value={d.day}>
                  {formatDay(d.day)} ({d.planned}/{d.capacity})
                </option>
              ))}
            </select>
            <TxButton
              disabled={day === undefined}
              steps={() =>
                day !== undefined
                  ? [
                      txStep("Varsayılan gün", {
                        ...contracts.seasons,
                        functionName: "producerSetHarvestDay",
                        args: [BigInt(season.season_id), BigInt(t.tree_id), day],
                      }),
                    ]
                  : null
              }
            >
              Günü ata
            </TxButton>
          </div>
        );
      })}
    </div>
  );
}

function FarmOperationForm() {
  const trees = useTrees();
  const { today } = useSimCalendar();
  const queryClient = useQueryClient();
  const [treeId, setTreeId] = useState<number>();
  const [type, setType] = useState("irrigation");
  const [day, setDay] = useState<string>("");
  const [quantity, setQuantity] = useState("");
  const [cost, setCost] = useState("");
  const [notes, setNotes] = useState("");
  const selectedTree = treeId ?? trees.data?.[0]?.tree_id;
  const session = useApiSession();
  const save = useMutation({
    mutationFn: async () => {
      if (selectedTree === undefined) throw new Error("Ağaç seçin");
      await session.ensure();
      return unwrap(
        api.POST("/trees/{tree_id}/farm-operations", {
          params: { path: { tree_id: selectedTree } },
          body: {
            day: day ? Number(day) : today,
            operation_type: type as S["FarmOperationIn"]["operation_type"],
            quantity: quantity || null,
            cost_wei: cost ? parseSim(cost).toString() : "0",
            notes: notes || null,
          },
        }),
      );
    },
    onSuccess: async () => {
      setQuantity("");
      setNotes("");
      await queryClient.invalidateQueries({ queryKey: ["api", "trees"] });
    },
  });
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <Field label="Ağaç">
        <select className="input" value={selectedTree} onChange={(e) => setTreeId(Number(e.target.value))}>
          {(trees.data ?? []).map((t) => (
            <option key={t.tree_id} value={t.tree_id}>
              {t.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="İşlem">
        <select className="input" value={type} onChange={(e) => setType(e.target.value)}>
          {Object.entries(OPERATION_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Gün" hint="Boş bırakılırsa bugün">
        <input
          className="input"
          value={day}
          onChange={(e) => setDay(e.target.value)}
          placeholder={String(today)}
        />
      </Field>
      <Field label="Miktar">
        <input
          className="input"
          value={quantity}
          onChange={(e) => setQuantity(e.target.value)}
          placeholder="40 L"
        />
      </Field>
      <Field label="Maliyet (SIM)">
        <input className="input" value={cost} onChange={(e) => setCost(e.target.value)} placeholder="0" />
      </Field>
      <Field label="Not">
        <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
      <div className="md:col-span-3">
        <button
          type="button"
          className="btn btn-primary"
          disabled={save.isPending || !session.ready}
          onClick={() => save.mutate()}
        >
          {save.isPending ? "Kaydediliyor…" : "Kaydet"}
        </button>
        {save.isError && <span className="ml-3 text-xs text-red-600">{save.error.message}</span>}
        {save.isSuccess && <span className="ml-3 text-xs text-leaf-700">Kaydedildi</span>}
      </div>
    </div>
  );
}

export function Producer() {
  // Forms are bound to the selected account: a new account starts from empty forms.
  const { address } = useConnection();
  return (
    <RoleGate role="PRODUCER_ROLE">
      <ProducerPanel key={address} />
    </RoleGate>
  );
}

function ProducerPanel() {
  const seasons = useSeasons();
  const cropName = useCropName();
  const { today } = useSimCalendar();
  return (
    <>
      <h1>Üretici paneli</h1>
      <p className="mb-3 text-xs text-stone-500">
        Bakım kaydı ve rapor belgesi API'ye yazılır; seçili hesapla açılmış bir oturum (SIWE) gerekir.
      </p>
      <ApiSessionNotice className="mb-3" />
      <QueryView query={seasons}>
        {(rows) => {
          const harvesting = rows.filter((s) => s.state === "Harvesting");
          const planning = rows.filter((s) => s.state === "Locked" && today > s.plan_deadline_day);
          // After the plan deadline the producer may move planned trees too (ADR-0011).
          const replannable = rows.filter(
            (s) => (s.state === "Locked" || s.state === "Harvesting") && today > s.plan_deadline_day,
          );
          return (
            <>
              <Card title="Hasat raporu">
                <p className="mb-4 text-sm text-stone-600">
                  Belge API'ye kaydedilir, keccak hash'i zincire yazılır. Rapor farklı bir denetçi onaylayınca
                  ürün talep edilebilir hale gelir; tahmin edilen miktar için hiçbir zaman token oluşmaz.
                </p>
                {harvesting.length === 0 ? (
                  <Empty>Hasat aşamasında sezon yok.</Empty>
                ) : (
                  harvesting.map((s) => (
                    <div key={s.season_id} className="space-y-3">
                      <h3 className="text-sm font-medium text-stone-700">
                        Sezon #{s.season_id} · {s.label} · {cropName(s.crop_id)}
                      </h3>
                      <HarvestReports season={s} />
                    </div>
                  ))
                )}
              </Card>
              {planning.length > 0 && (
                <Card title="Varsayılan hasat günleri">
                  <p className="mb-4 text-sm text-stone-600">
                    Gün seçme süresi doldu. Hak sahibinin seçmediği ağaçlara kapasiteye uyarak gün atayın;
                    hasat ancak bütün ağaçların günü belli olunca başlar.
                  </p>
                  {planning.map((s) => (
                    <div key={s.season_id} className="space-y-2">
                      <h3 className="text-sm font-medium text-stone-700">Sezon #{s.season_id}</h3>
                      <DefaultDays season={s} />
                    </div>
                  ))}
                </Card>
              )}
              {replannable.length > 0 && (
                <Card title="Hasat günlerini toplu değiştir">
                  <p className="mb-4 text-sm text-stone-600">
                    Planlı ağaçları başka güne taşıyın (ör. yağmurlu günü erteleyin) ya da günleri dengeleyin.
                    Önizleme sözleşmenin kurallarıyla hesaplanır; 50 ağaçta bir imza.
                  </p>
                  {replannable.map((s) => (
                    <div key={s.season_id} className="space-y-2">
                      <h3 className="text-sm font-medium text-stone-700">
                        Sezon #{s.season_id} · {s.label} · {cropName(s.crop_id)}
                      </h3>
                      <Replan season={s} />
                    </div>
                  ))}
                </Card>
              )}
            </>
          );
        }}
      </QueryView>
      <Card title="Bakım kaydı">
        <FarmOperationForm />
      </Card>
    </>
  );
}
