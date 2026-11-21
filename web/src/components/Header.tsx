import { NavLink } from "react-router";
import { useConnect, useConnection, useConnectors, useDisconnect } from "wagmi";

import { useChainView } from "../lib/chainState";
import { devAccountFor, devConnectorId, getDevAccounts } from "../lib/connectors";
import { useApiSession } from "../lib/apiSession";
import { useClock, useIndexerStatus } from "../lib/queries";
import { shortAddress } from "../lib/units";
import { useSignIn } from "../lib/useSignIn";
import { useRoles } from "../lib/roles";
import { TodoBadge } from "./Todo";
import { TxPanel } from "./TxPanel";

const NAV = [
  { to: "/", label: "Panel" },
  { to: "/trees", label: "Ağaçlar" },
  { to: "/seasons", label: "Sezonlar" },
  { to: "/market", label: "Pazar" },
  { to: "/borsa", label: "Borsa" },
  { to: "/lots", label: "Partiler" },
  { to: "/analytics", label: "Analiz" },
];

const ROLE_NAV = [
  { to: "/producer", label: "Üretici", role: "PRODUCER_ROLE" },
  { to: "/auditor", label: "Denetçi", role: "AUDITOR_ROLE" },
  { to: "/admin", label: "Yönetim", role: "DEFAULT_ADMIN_ROLE" },
] as const;

function IndexerDot() {
  const { data, error } = useIndexerStatus();
  const lag = data?.lag_blocks;
  const [color, text] = error
    ? ["bg-red-500", "API'ye ulaşılamıyor"]
    : data?.head_block == null
      ? ["bg-red-500", "Zincire ulaşılamıyor"]
      : lag == null || lag > 2 || data.sync_status !== "synced"
        ? ["bg-amber-500", `Indexer geride (${lag ?? "?"} blok) · veri blok ${data.as_of_block ?? "–"}`]
        : ["bg-leaf-600", `Indexer güncel · veri blok ${data.as_of_block}`];
  return (
    <span className="flex items-center gap-1.5 text-xs text-stone-500" title={text}>
      <span className={`size-2 rounded-full ${color}`} />
      <span className="hidden lg:inline">{text}</span>
    </span>
  );
}

/** The API now serves another deployment (dev-reset, new Anvil): data on this page and in the
 *  wallet may belong to the old chain, so offer a full reload instead of mixing the two. */
function ChainResetBanner() {
  const { chainReset } = useChainView();
  if (!chainReset) return null;
  return (
    <div
      role="alert"
      className="flex items-center justify-center gap-3 bg-red-50 py-1.5 text-xs text-red-800"
    >
      Zincir sıfırlandı (yeni deployment); bu sayfadaki veriler eski zincire ait olabilir.
      <button type="button" className="btn btn-secondary py-0.5" onClick={() => window.location.reload()}>
        Sayfayı yenile
      </button>
    </div>
  );
}

function ClockChip() {
  const { data } = useClock();
  if (!data) return null;
  const date = data.date
    ? new Date(data.date).toLocaleDateString("tr-TR", { day: "numeric", month: "short", year: "numeric" })
    : "";
  return (
    <span className="rounded-lg bg-stone-100 px-2.5 py-1 text-xs text-stone-700" title="Simülasyon günü">
      Gün <b className="tabular-nums">{data.day}</b> {date && `· ${date}`}
    </span>
  );
}

function AccountSwitcher() {
  const { address, connector } = useConnection();
  const connectors = useConnectors();
  const { connect } = useConnect();
  const { disconnect } = useDisconnect();
  const injected = connectors.find((c) => c.type === "injected");
  const devById = new Map(connectors.map((c) => [c.id, c]));
  const current = devAccountFor(address);

  return (
    <select
      aria-label="Hesap"
      className="input w-auto py-1.5"
      value={connector?.id ?? ""}
      onChange={(e) => {
        const id = e.target.value;
        if (!id) return disconnect();
        const target = devById.get(id);
        if (target) {
          if (connector) disconnect();
          connect({ connector: target });
        }
      }}
      title={address}
    >
      <option value="">Hesap seçin…</option>
      {getDevAccounts()
        .filter((a) => devById.has(devConnectorId(a)))
        .map((a) => (
          <option key={a.key} value={devConnectorId(a)}>
            {a.label} · {a.hint}
          </option>
        ))}
      {injected && <option value={injected.id}>Tarayıcı cüzdanı (MetaMask)</option>}
      {address && !current && connector?.type === "injected" && (
        <option value={connector.id} disabled>
          {shortAddress(address)}
        </option>
      )}
    </select>
  );
}

function SessionButton() {
  const { status } = useApiSession();
  const { signIn, signOut, busy, error } = useSignIn();
  if (status.kind === "no-wallet") return null;
  if (status.kind === "ok") {
    return (
      <button
        type="button"
        className="btn btn-ghost py-1.5 text-xs"
        onClick={() => void signOut()}
        title="Oturumu kapat"
      >
        Oturum açık · çıkış
      </button>
    );
  }
  return (
    <span className="flex items-center gap-2">
      <button
        type="button"
        className="btn btn-secondary py-1.5 text-xs"
        disabled={busy}
        onClick={() => void signIn()}
      >
        {busy
          ? "İmzalanıyor…"
          : status.kind === "stale"
            ? "Bu hesapla yeniden giriş yap"
            : "Giriş yap (SIWE)"}
      </button>
      {status.kind === "stale" && (
        <span className="text-xs text-amber-700" title={status.session}>
          Oturum başka hesapta ({shortAddress(status.session)})
        </span>
      )}
      {error && <span className="text-xs text-red-600">{error}</span>}
    </span>
  );
}

export function Header() {
  const roles = useRoles();
  const link = ({ isActive }: { isActive: boolean }) =>
    `rounded-lg px-3 py-1.5 text-sm ${isActive ? "bg-brand-50 font-medium text-brand-700" : "text-stone-600 hover:bg-stone-100"}`;
  return (
    <header className="sticky top-0 z-10 border-b border-stone-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <NavLink to="/" className="flex items-center gap-2 font-semibold">
          <img src="/citrus.svg" alt="" className="size-6" />
          Citrus
        </NavLink>
        <nav className="flex flex-wrap gap-1">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} className={link}>
              {n.label}
            </NavLink>
          ))}
          {ROLE_NAV.filter((n) => roles.has(n.role)).map((n) => (
            <NavLink key={n.to} to={n.to} className={link}>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <IndexerDot />
          <ClockChip />
          <TodoBadge />
          <TxPanel />
          <SessionButton />
          <AccountSwitcher />
        </div>
      </div>
      <ChainResetBanner />
      <div className="bg-amber-50 py-1 text-center text-xs text-amber-800">
        Simülasyon: ağaçlar, ürünler ve SIM gerçek değer, mülkiyet veya teslim hakkı taşımaz.
      </div>
    </header>
  );
}
