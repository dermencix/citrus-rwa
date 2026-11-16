import { Link } from "react-router";
import { useConnection } from "wagmi";

import { describe, type HistoryEntry, type Part, type Subject } from "../lib/history";
import { useHistory } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { shortHash } from "../lib/units";
import { Address, Badge, Card, Empty, QueryView } from "./ui";

function PartView({ part, you }: { part: Part; you?: string }) {
  if ("address" in part) return <Address value={part.address} you={you} />;
  if ("link" in part)
    return (
      <Link to={part.link} className="text-brand-700 hover:underline">
        {part.label}
      </Link>
    );
  return <>{part.text}</>;
}

function Row({ entry, subject, you }: { entry: HistoryEntry; subject: Subject; you?: string }) {
  const { formatDay } = useSimCalendar();
  const { title, tone, parts } = describe(entry, subject);
  return (
    <li className="relative border-l-2 border-stone-200 pb-4 pl-4 last:pb-0">
      <span className="absolute top-1.5 -left-[5px] size-2 rounded-full bg-stone-400" />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={tone}>{title}</Badge>
        <span className="text-xs text-stone-500">{formatDay(entry.day)}</span>
      </div>
      {parts.length > 0 && (
        <div className="mt-1 text-sm text-stone-700">
          {parts.map((part, i) => (
            <PartView key={i} part={part} you={you} />
          ))}
        </div>
      )}
      <div className="mt-0.5 font-mono text-xs text-stone-400" title={entry.tx_hash}>
        blok {entry.block_number} · {shortHash(entry.tx_hash)}
      </div>
    </li>
  );
}

/** The object's chain events as a timeline, newest first. */
export function HistoryCard(subject: Subject) {
  const history = useHistory(subject.kind, subject.id);
  const { address } = useConnection();
  return (
    <Card title="Geçmiş">
      <QueryView query={history}>
        {(entries) =>
          entries.length === 0 ? (
            <Empty>Henüz kayıt yok.</Empty>
          ) : (
            <ol aria-label="Olay geçmişi">
              {[...entries].reverse().map((entry) => (
                <Row
                  key={`${entry.block_number}-${entry.log_index}`}
                  entry={entry}
                  subject={subject}
                  you={address?.toLowerCase()}
                />
              ))}
            </ol>
          )
        }
      </QueryView>
    </Card>
  );
}
