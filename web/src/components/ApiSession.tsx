import { useApiSession } from "../lib/apiSession";
import { useSignIn } from "../lib/useSignIn";

/** Why an API write is blocked, with a sign-in for the selected wallet. Renders nothing when the
 *  session belongs to that wallet. */
export function ApiSessionNotice({ className = "" }: { className?: string }) {
  const { status, message } = useApiSession();
  const { signIn, busy, error } = useSignIn();
  if (!message) return null;
  return (
    <div
      className={`rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 ${className}`}
      role="alert"
      data-api-session={status.kind}
    >
      <span>{message}</span>
      {(status.kind === "none" || status.kind === "stale") && (
        <button
          type="button"
          className="btn btn-secondary ml-3 py-1 text-xs"
          disabled={busy}
          onClick={() => void signIn()}
        >
          {busy
            ? "İmzalanıyor…"
            : status.kind === "stale"
              ? "Bu hesapla yeniden giriş yap"
              : "Giriş yap (SIWE)"}
        </button>
      )}
      {error && <span className="ml-2 text-red-700">{error}</span>}
    </div>
  );
}
