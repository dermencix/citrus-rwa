import { Link } from "react-router";

import { actionCount, daysLeftText } from "../lib/todo";
import { useTodos } from "../lib/useTodos";
import { Card } from "./ui";

/** Links to the page where the action happens; `/#…` scrolls on the dashboard itself. */
function TodoLink({ href }: { href: string }) {
  const hash = href.startsWith("/#") ? href.slice(1) : undefined;
  return (
    <Link
      className="shrink-0 text-xs font-medium text-brand-700"
      to={href}
      onClick={() => {
        if (hash) setTimeout(() => document.querySelector(hash)?.scrollIntoView({ behavior: "smooth" }), 0);
      }}
    >
      Git →
    </Link>
  );
}

/** "Yapılacak işler" on the dashboard: nearest deadline first. */
export function TodoPanel() {
  const { items } = useTodos();
  if (!items) return null;
  return (
    <Card title="Yapılacak işler">
      {items.length === 0 ? (
        <p className="text-sm text-stone-500">Şu an sizi bekleyen bir iş yok.</p>
      ) : (
        <ul className="divide-y divide-stone-100" aria-label="Yapılacak işler">
          {items.map((t) => (
            <li
              key={t.id}
              className="flex items-center justify-between gap-3 py-2 text-sm"
              data-todo={t.kind}
              data-days-left={t.daysLeft ?? ""}
            >
              <div className="min-w-0">
                <div className={t.action ? "font-medium" : "text-stone-500"}>
                  {t.title}
                  {!t.action && <span className="ml-2 text-xs text-stone-400">(bilgi)</span>}
                </div>
                <div className="text-xs text-stone-500">
                  {t.detail}
                  {t.daysLeft !== null && (
                    <span className={`ml-2 ${t.daysLeft <= 2 ? "font-medium text-amber-700" : ""}`}>
                      · {daysLeftText(t.daysLeft)}
                    </span>
                  )}
                </div>
              </div>
              <TodoLink href={t.href} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** Header shortcut: the number of things to do, linking to the dashboard panel. */
export function TodoBadge() {
  const { items } = useTodos();
  const count = items ? actionCount(items) : 0;
  if (count === 0) return null;
  return (
    <Link
      to="/"
      className="btn btn-ghost py-1.5 text-xs"
      title="Yapılacak işler"
      aria-label={`Yapılacak işler: ${count}`}
    >
      Yapılacak
      <span className="ml-1.5 rounded-full bg-brand-600 px-1.5 text-[11px] font-semibold text-white">
        {count}
      </span>
    </Link>
  );
}
