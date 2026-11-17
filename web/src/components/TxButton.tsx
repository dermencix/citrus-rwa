import { type ReactNode, useState } from "react";
import { useConnection, useSwitchChain } from "wagmi";

import { useAppConfig } from "../lib/config";
import { explainError } from "../lib/errors";
import { shortHash } from "../lib/units";
import { useTx } from "../lib/txTracker";
import { type TxState, type TxStep, isResumable } from "../lib/useTx";

export const PHASE_TEXT: Record<TxState["phase"], string> = {
  idle: "",
  simulating: "Kontrol ediliyor…",
  signing: "İmza bekleniyor…",
  pending: "Zincire gönderildi, onay bekleniyor…",
  indexing: "Onaylandı, indexleniyor…",
  done: "Tamamlandı",
  unconfirmed: "Gönderildi, sonucu bilinmiyor",
  unindexed: "Zincirde gerçekleşti, görünüm henüz güncel değil",
  error: "Hata",
};

/** "Mined, not indexed yet" is not "failed": say which block the read models reached. */
export function lagText({ minedBlock, asOfBlock }: Pick<TxState, "minedBlock" | "asOfBlock">): string {
  const mined = minedBlock !== undefined ? ` (blok ${minedBlock})` : "";
  const shown = asOfBlock != null ? `, gösterilen veri ${asOfBlock}. blokta` : ", indexer henüz veri yazmadı";
  return `işlem zincirde gerçekleşti${mined}${shown}; indexer yetişince yenilenir (citrus index --follow çalışıyor mu?)`;
}

export function TxStatus({ state }: { state: TxState }) {
  if (state.phase === "idle") return null;
  const step = state.stepCount > 1 ? `${state.stepIndex + 1}/${state.stepCount} · ${state.stepLabel} · ` : "";
  const tone =
    state.phase === "error"
      ? "text-red-700"
      : state.phase === "unconfirmed" || state.phase === "unindexed"
        ? "text-amber-700"
        : state.phase === "done"
          ? "text-leaf-700"
          : "text-stone-500";
  const text =
    state.phase === "error" || state.phase === "unconfirmed"
      ? (state.error ?? PHASE_TEXT[state.phase])
      : state.phase === "unindexed"
        ? (state.error ?? `${PHASE_TEXT.unindexed} — ${lagText(state)}`)
        : PHASE_TEXT[state.phase];
  return (
    <div className={`mt-2 text-xs ${tone}`} role="status">
      <span>
        {step}
        {text}
      </span>
      {state.hash && (
        <span className="ml-2 font-mono text-stone-400" title={state.hash} data-tx-hash={state.hash}>
          {shortHash(state.hash)}
        </span>
      )}
    </div>
  );
}

/** A button that runs one or more contract writes through the full lifecycle and shows progress. */
export function TxButton({
  steps,
  children,
  disabled,
  variant = "primary",
  onDone,
}: {
  /** Built on click; may be async (e.g. store evidence in the API first) and return null to abort. */
  steps: () => TxStep[] | null | Promise<TxStep[] | null>;
  children: ReactNode;
  disabled?: boolean;
  variant?: "primary" | "secondary";
  onDone?: () => void;
}) {
  const { state, run, retry, reset, busy } = useTx();
  const [prepError, setPrepError] = useState<string>();
  const [preparing, setPreparing] = useState(false);
  const expected = useAppConfig().config.chain_id;
  const { isConnected, chainId } = useConnection();
  const switchChain = useSwitchChain();
  // A sent transaction with an unknown outcome must not be sent again by accident: its retry
  // comes first (and only reads the chain).
  const unconfirmed = state.phase === "unconfirmed";
  // Not while a write is running: useTx itself stops at the next step if the chain changes.
  if (isConnected && chainId !== expected && !busy && !preparing && !unconfirmed) {
    return (
      <div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={switchChain.isPending}
          onClick={() => switchChain.mutate({ chainId: expected })}
        >
          {switchChain.isPending ? "Ağ değiştiriliyor…" : "Ağı değiştir"}
        </button>
        <div className="mt-2 text-xs text-amber-700" role="status">
          Cüzdan yanlış ağda (zincir {chainId}); bu işlem için zincir {expected} gerekiyor.
          {switchChain.error && ` ${explainError(switchChain.error).message}`}
        </div>
      </div>
    );
  }
  return (
    <div>
      <button
        type="button"
        className={`btn ${variant === "primary" ? "btn-primary" : "btn-secondary"}`}
        disabled={disabled || busy || preparing || unconfirmed}
        onClick={async () => {
          setPrepError(undefined);
          setPreparing(true);
          let list: TxStep[] | null;
          try {
            list = await steps();
          } catch (e) {
            setPrepError(e instanceof Error ? e.message : String(e));
            return;
          } finally {
            setPreparing(false);
          }
          if (list && (await run(list))) onDone?.();
        }}
      >
        {busy || preparing ? "İşleniyor…" : children}
      </button>
      {prepError ? <div className="mt-2 text-xs text-red-700">{prepError}</div> : <TxStatus state={state} />}
      {!prepError && isResumable(state) && (
        <div className="mt-1 flex gap-3 text-xs">
          <button
            type="button"
            className="underline text-stone-600 hover:text-stone-900"
            onClick={async () => {
              // onDone already ran when the steps were mined (`unindexed`), not when unconfirmed.
              if ((await retry()) && unconfirmed) onDone?.();
            }}
          >
            Yeniden dene
          </button>
          {unconfirmed && (
            <button type="button" className="underline text-stone-500 hover:text-stone-900" onClick={reset}>
              Kapat
            </button>
          )}
        </div>
      )}
    </div>
  );
}
