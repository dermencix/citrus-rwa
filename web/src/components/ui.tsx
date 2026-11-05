import { useState, type ReactNode } from "react";

import { formatKg, formatSim, shortAddress } from "../lib/units";
import { devAccountFor } from "../lib/connectors";

export function Address({ value, you }: { value: string; you?: string }) {
  const [copied, setCopied] = useState(false);
  const dev = devAccountFor(value);
  const isYou = you !== undefined && you.toLowerCase() === value.toLowerCase();
  return (
    <button
      type="button"
      title={value}
      className="inline-flex items-center gap-1.5 rounded font-mono text-xs text-stone-700 hover:text-brand-700"
      onClick={() => {
        void navigator.clipboard?.writeText(value);
        setCopied(true);
        setTimeout(() => setCopied(false), 1200);
      }}
    >
      {dev && <span className="font-sans font-medium text-stone-900">{dev.label}</span>}
      <span>{shortAddress(value)}</span>
      {isYou && <span className="badge bg-brand-100 text-brand-700">siz</span>}
      {copied && <span className="font-sans text-leaf-700">kopyalandı</span>}
    </button>
  );
}

export const Kg = ({ grams }: { grams: number | bigint }) => (
  <span className="tabular-nums">{formatKg(grams)}</span>
);

export const Sim = ({ wei }: { wei: string | bigint }) => (
  <span className="tabular-nums">{formatSim(wei)}</span>
);

const TONES = {
  neutral: "bg-stone-100 text-stone-700",
  brand: "bg-brand-100 text-brand-700",
  green: "bg-leaf-100 text-leaf-700",
  red: "bg-red-100 text-red-700",
  blue: "bg-sky-100 text-sky-700",
  amber: "bg-amber-100 text-amber-800",
} as const;

export type Tone = keyof typeof TONES;

export const Badge = ({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) => (
  <span className={`badge ${TONES[tone]}`}>{children}</span>
);

const STATUS: Record<string, [string, Tone]> = {
  // seasons
  Open: ["Açık", "blue"],
  Snapshotting: ["Snapshot sürüyor", "amber"],
  Locked: ["Hak sahipleri kesin", "brand"],
  Harvesting: ["Hasat", "green"],
  Finalized: ["Kapandı", "neutral"],
  // lots
  Active: ["Geçerli", "green"],
  Expired: ["Süresi doldu", "red"],
  Closed: ["Kapandı", "neutral"],
  // reports
  Pending: ["Onay bekliyor", "amber"],
  Approved: ["Onaylandı", "green"],
  Rejected: ["Reddedildi", "red"],
};

export function StatusBadge({ status }: { status: string }) {
  const [label, tone] = STATUS[status] ?? [status, "neutral" as Tone];
  return <Badge tone={tone}>{label}</Badge>;
}

export function Card({
  title,
  actions,
  children,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card">
      {(title || actions) && (
        <div className="mb-4 flex items-center justify-between gap-3">
          {title && <h2>{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export const Stat = ({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) => (
  <div className="card">
    <div className="label">{label}</div>
    <div className="text-xl font-semibold">{value}</div>
    {hint && <div className="mt-1 text-xs text-stone-500">{hint}</div>}
  </div>
);

export const Empty = ({ children }: { children: ReactNode }) => (
  <p className="py-6 text-center text-sm text-stone-500">{children}</p>
);

export function Loading() {
  return <p className="py-6 text-center text-sm text-stone-400">Yükleniyor…</p>;
}

export function ErrorNote({ error }: { error: unknown }) {
  return (
    <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

/** Renders loading / error / content for a TanStack Query result. */
export function QueryView<T>({
  query,
  children,
}: {
  query: { data: T | undefined; isLoading: boolean; error: unknown };
  children: (data: T) => ReactNode;
}) {
  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorNote error={query.error} />;
  if (query.data === undefined) return null;
  return <>{children(query.data)}</>;
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-stone-500">{hint}</span>}
    </label>
  );
}

export const treeLabel = (id: number) => `TREE-${String(id).padStart(4, "0")}`;

/** Lets wide tables scroll sideways on phones instead of widening the page. */
export const TableScroll = ({ children }: { children: ReactNode }) => (
  <div className="-mx-5 overflow-x-auto px-5">{children}</div>
);

/** A label/value line inside a <dl>. */
export const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="flex items-center justify-between gap-3">
    <dt className="text-stone-500">{label}</dt>
    <dd className="text-right">{children}</dd>
  </div>
);
