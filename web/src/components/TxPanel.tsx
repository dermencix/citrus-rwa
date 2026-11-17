import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { devAccountFor } from "../lib/connectors";
import { useTxEntries, useTxTracker } from "../lib/txTracker";
import { type TxEntry, entryPhase, isUnfinished, txStore, unfinishedCount } from "../lib/txStore";
import { shortAddress, shortHash } from "../lib/units";
import { isResumable, resumeLabel, stepStatesOf } from "../lib/useTx";
import { PHASE_TEXT, TxSteps, lagText } from "./TxButton";

const TIME = new Intl.DateTimeFormat("tr-TR", { hour: "2-digit", minute: "2-digit" });

function entryText(entry: TxEntry): string {
  const phase = entryPhase(entry);
  if (phase === "replaced") return entry.error ?? "İşlem cüzdanda iptal edildi ya da değiştirildi";
  if (phase === "error" || phase === "unconfirmed" || phase === "interrupted")
    return entry.error ?? PHASE_TEXT[phase];
  if (phase === "unindexed") return entry.error ?? `${PHASE_TEXT.unindexed} — ${lagText(entry)}`;
  return PHASE_TEXT[phase];
}

const TONE: Record<string, string> = {
  done: "text-leaf-700",
  error: "text-red-700",
  replaced: "text-red-700",
  unconfirmed: "text-amber-700",
  unindexed: "text-amber-700",
  interrupted: "text-amber-700",
};

function EntryRow({ entry, onNavigate }: { entry: TxEntry; onNavigate: () => void }) {
  const tracker = useTxTracker();
  const phase = entryPhase(entry);
  // Something is left to sign (not only to look up): only the flow's own builder can do that.
  const needsBuilder =
    entry.phase !== "unindexed" &&
    stepStatesOf(entry).some((s) => s.status === "pending" || s.status === "failed");
  const account = entry.account ? (devAccountFor(entry.account)?.label ?? shortAddress(entry.account)) : "—";
  return (
    <li
      className="border-b border-stone-100 py-2 last:border-0"
      data-tx-entry={entry.id}
      data-tx-phase={phase}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-sm font-medium" title={entry.title}>
          {entry.title || "İşlem"}
        </span>
        <span className="shrink-0 text-xs text-stone-400">{TIME.format(entry.createdAt)}</span>
      </div>
      <div className={`text-xs ${TONE[phase] ?? "text-stone-500"}`}>
        {entry.stepCount > 1 && `${entry.stepIndex + 1}/${entry.stepCount} · `}
        {entryText(entry)}
      </div>
      <TxSteps state={entry} />
      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-500">
        {entry.hash && (
          <span className="font-mono" title={entry.hash}>
            {shortHash(entry.hash)}
          </span>
        )}
        <span title={entry.account}>{account}</span>
        <Link className="text-brand-700" to={entry.path} onClick={onNavigate}>
          Sayfaya git
        </Link>
        {isResumable(entry) &&
          !tracker.isRunning(entry.id) &&
          (needsBuilder && !tracker.hasBuilder(entry.flowId) ? (
            // The steps left must be built from the flow's page (fresh prices, amounts, ids).
            <span className="text-amber-700">Kalan adımlar sayfasından tamamlanır</span>
          ) : (
            <button
              type="button"
              className="text-brand-700 underline"
              onClick={() => void tracker.retry(entry.id)}
            >
              {resumeLabel(entry)}
            </button>
          ))}
      </div>
    </li>
  );
}

/** Header entry point: recent transactions of this deployment, with a badge for unfinished ones. */
export function TxPanel() {
  const entries = useTxEntries();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const count = unfinishedCount(entries);
  const finished = entries.some((e) => !isUnfinished(e));

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        className="btn btn-ghost py-1.5 text-xs"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        İşlemler
        {count > 0 && (
          <span
            className="ml-1.5 rounded-full bg-amber-500 px-1.5 text-[11px] font-semibold text-white"
            aria-label={`${count} işlem sürüyor`}
          >
            {count}
          </span>
        )}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label="Son işlemler"
          className="absolute right-0 z-30 mt-2 w-96 max-w-[calc(100vw-2rem)] rounded-lg border border-stone-200 bg-white p-3 shadow-lg"
        >
          {txStore.chainReset && (
            <p className="mb-2 text-xs text-red-700">Zincir sıfırlandı: eski zincirin işlemleri gizlendi.</p>
          )}
          {entries.length === 0 ? (
            <p className="text-xs text-stone-500">Bu zincirde henüz işlem yok.</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {entries.map((e) => (
                <EntryRow key={e.id} entry={e} onNavigate={() => setOpen(false)} />
              ))}
            </ul>
          )}
          {finished && (
            <button
              type="button"
              className="mt-2 text-xs text-stone-500 underline hover:text-stone-900"
              onClick={() => txStore.clearFinished()}
            >
              Bitenleri temizle
            </button>
          )}
        </div>
      )}
    </div>
  );
}
