/** Fetches what `buildTodos` needs with the app's existing (cached, indexer-refreshed) queries. */
import { useConnection } from "wagmi";

import { useLots, usePortfolio, useReports, useSeasons } from "./queries";
import { useRoles } from "./roles";
import { useSimCalendar } from "./time";
import { type TodoItem, buildTodos } from "./todo";

export function useTodos(): { items: TodoItem[] | undefined } {
  const { address } = useConnection();
  const roles = useRoles();
  const { today, ready } = useSimCalendar();
  const portfolio = usePortfolio(address);
  const seasons = useSeasons();
  const lots = useLots();
  const auditor = roles.has("AUDITOR_ROLE");
  const producer = roles.has("PRODUCER_ROLE") && Boolean(address);
  const pending = useReports({ status: "Pending" }, auditor);
  const pendingMine = useReports({ status: "Pending", producer: address }, producer);

  const loaded =
    address &&
    ready &&
    portfolio.data &&
    seasons.data &&
    lots.data &&
    (!auditor || pending.data) &&
    (!producer || pendingMine.data);
  if (!loaded) return { items: undefined };
  return {
    items: buildTodos({
      account: address,
      today,
      roles,
      seasons: seasons.data,
      portfolio: portfolio.data,
      lotExpiry: new Map(lots.data.map((l) => [l.lot_id, l.expiry_day])),
      pendingReports: pending.data ?? [],
      pendingProducerReports: pendingMine.data ?? [],
    }),
  };
}
