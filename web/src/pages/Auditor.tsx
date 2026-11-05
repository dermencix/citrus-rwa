import { useState } from "react";
import { keccak256, toHex } from "viem";
import { useConnection } from "wagmi";

import { RoleGate } from "../components/RoleGate";
import { TxButton } from "../components/TxButton";
import { Address, Card, Empty, Kg, QueryView, treeLabel } from "../components/ui";
import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { useReports } from "../lib/queries";
import { shortHash } from "../lib/units";
import { txStep } from "../lib/useTx";

const GRADES: Record<number, string> = { 1: "A", 2: "B", 3: "C" };

function ReportReview({ report }: { report: S["ReportOut"] }) {
  const contracts = useContracts();
  const { address } = useConnection();
  const [reason, setReason] = useState("");
  const id = BigInt(report.report_id);
  const own = address?.toLowerCase() === report.submitter;
  return (
    <div className="rounded-lg border border-stone-200 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm">
          <b>Rapor #{report.report_id}</b> · {treeLabel(report.tree_id)} · sezon #{report.season_id}
        </div>
        <div className="text-sm">
          <Kg grams={report.grams} /> · {GRADES[report.grade] ?? report.grade} kalite
        </div>
      </div>
      <div className="mt-2 text-xs text-stone-500">
        Gönderen <Address value={report.submitter} you={address} /> · hash{" "}
        <span className="font-mono">{shortHash(report.report_hash)}</span>
      </div>
      {report.evidence ? (
        <pre className="mt-3 overflow-x-auto rounded-lg bg-stone-50 p-3 text-xs">
          {JSON.stringify(report.evidence, null, 2)}
        </pre>
      ) : (
        <p className="mt-3 text-xs text-amber-700">Bu hash için kayıtlı belge yok.</p>
      )}
      {own && (
        <p className="mt-3 text-xs text-red-600">
          Bu raporu siz gönderdiniz; kontrat kendi raporunuzu onaylamanıza izin vermez.
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-start gap-3">
        <TxButton
          steps={() => [txStep("Onay", { ...contracts.seasons, functionName: "approveReport", args: [id] })]}
        >
          Onayla
        </TxButton>
        <input
          className="input w-60"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Ret gerekçesi"
        />
        <TxButton
          variant="secondary"
          disabled={!reason.trim()}
          steps={() => [
            txStep("Ret", {
              ...contracts.seasons,
              functionName: "rejectReport",
              args: [id, keccak256(toHex(reason.trim()))],
            }),
          ]}
        >
          Reddet
        </TxButton>
      </div>
    </div>
  );
}

export function Auditor() {
  const pending = useReports({ status: "Pending" });
  return (
    <RoleGate role="AUDITOR_ROLE">
      <h1>Denetçi paneli</h1>
      <Card title="Onay bekleyen raporlar">
        <QueryView query={pending}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Bekleyen rapor yok.</Empty>
            ) : (
              <div className="space-y-4">
                {rows.map((r) => (
                  <ReportReview key={r.report_id} report={r} />
                ))}
              </div>
            )
          }
        </QueryView>
      </Card>
    </RoleGate>
  );
}
