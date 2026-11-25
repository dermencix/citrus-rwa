import { HONESTY, type Honesty } from "../lib/honesty";
import { Badge } from "./ui";

/** One of the honesty labels (M8.6): the same words wherever the same kind of number is shown. */
export function HonestyBadge({ kind }: { kind: Honesty }) {
  const h = HONESTY[kind];
  return (
    <span title={h.hint} data-honesty={kind}>
      <Badge tone={h.tone}>{h.label}</Badge>
    </span>
  );
}
