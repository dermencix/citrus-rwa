import { NavLink } from "react-router";
import { useConnect, useConnection, useConnectors, useDisconnect } from "wagmi";

import { devAccountFor, devConnectorId, getDevAccounts } from "../lib/connectors";
import { useClock, useIndexerStatus, useMe } from "../lib/queries";
import { shortAddress } from "../lib/units";
import { useSignIn } from "../lib/useSignIn";
import { useRoles } from "../lib/roles";

const NAV = [
  { to: "/", label: "Panel" },
  { to: "/trees", label: "Ağaçlar" },
  { to: "/seasons", label: "Sezonlar" },
  { to: "/market", label: "Pazar" },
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
      : lag == null || lag > 2
        ? ["bg-amber-500", `Indexer geride (${lag ?? "?"} blok)`]
        : ["bg-leaf-600", `Indexer güncel · blok ${data.head_block}`];
  return (
    <span className="flex items-center gap-1.5 text-xs text-stone-500" title={text}>
      <span className={`size-2 rounded-full ${color}`} />
      <span className="hidden lg:inline">{text}</span>
    </span>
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
  const { address } = useConnection();
  const { data: me } = useMe();
  const { signIn, signOut, busy, error } = useSignIn();
  if (!address) return null;
  const signedInAsCurrent = me && me.address.toLowerCase() === address.toLowerCase();
  if (signedInAsCurrent) {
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
        {busy ? "İmzalanıyor…" : "Giriş yap (SIWE)"}
      </button>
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
          <SessionButton />
          <AccountSwitcher />
        </div>
      </div>
      <div className="bg-amber-50 py-1 text-center text-xs text-amber-800">
        Simülasyon: ağaçlar, ürünler ve SIM gerçek değer, mülkiyet veya teslim hakkı taşımaz.
      </div>
    </header>
  );
}
