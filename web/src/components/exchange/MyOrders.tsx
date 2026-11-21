/** The trader's open orders with the three ways out: the engine (needs a SIWE session), the chain
 *  for one order, and the chain for all of them (epoch). The chain ways need no operator. */
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useConnection } from "wagmi";

import { api, type S, unwrap } from "../../lib/api";
import { useApiSession } from "../../lib/apiSession";
import { useContracts } from "../../lib/config";
import { explainError } from "../../lib/errors";
import { EXCHANGE_KEY, useMySpotOrders } from "../../lib/queries";
import { BUY, fromApiOrder, orderTuple } from "../../lib/spotOrder";
import { formatKg, formatSimPerKg } from "../../lib/units";
import { txStep } from "../../lib/useTx";
import { ApiSessionNotice } from "../ApiSession";
import { TxButton } from "../TxButton";
import { Badge, Empty, TableScroll } from "../ui";

const STATUS: Record<S["SpotOrderOut"]["status"], string> = {
  open: "Açık",
  partially_filled: "Kısmen doldu",
  filled: "Doldu",
  cancelled: "İptal",
  expired: "Süresi doldu",
  stale: "Bayat",
};

function EngineCancel({ order }: { order: S["SpotOrderOut"] }) {
  const session = useApiSession();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  return (
    <>
      <button
        type="button"
        className="btn btn-secondary py-1 text-xs"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(undefined);
          try {
            await session.ensure();
            await unwrap(
              api.POST("/exchange/orders/{order_hash}/cancel", {
                params: { path: { order_hash: order.order_hash } },
              }),
            );
          } catch (e) {
            setError(explainError(e).message);
          } finally {
            setBusy(false);
            await queryClient.invalidateQueries({ queryKey: EXCHANGE_KEY });
          }
        }}
      >
        Motorda iptal
      </button>
      {error && <span className="text-xs text-red-600">{error}</span>}
    </>
  );
}

export function MyOrders({ lotId, live }: { lotId?: number; live: boolean }) {
  const { address } = useConnection();
  const contracts = useContracts();
  const orders = useMySpotOrders(address?.toLowerCase(), "open", live);
  if (!address) return <Empty>Emirlerinizi görmek için bir hesap seçin.</Empty>;
  const list = (orders.data ?? []).filter((o) => lotId === undefined || o.lot_id === lotId);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <TxButton
          variant="secondary"
          flowId="spot-epoch"
          steps={() => [
            txStep("Toplu iptal", { ...contracts.spot, functionName: "incrementEpoch", args: [] }),
          ]}
        >
          Bütün emirlerimi zincirde iptal et
        </TxButton>
        <span className="text-xs text-stone-500">
          Borsadaki bütün emirleriniz geçersizleşir (pazar ilanlarınız etkilenmez).
        </span>
      </div>
      <ApiSessionNotice />
      {list.length === 0 ? (
        <Empty>Açık emriniz yok.</Empty>
      ) : (
        <TableScroll>
          <table className="w-full text-sm" aria-label="Açık emirlerim">
            <thead>
              <tr className="text-left text-xs text-stone-500">
                <th>Parti</th>
                <th>Yön</th>
                <th>Fiyat</th>
                <th>Kalan</th>
                <th>Uzlaşan</th>
                <th>Durum</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.map((o) => (
                <tr
                  key={o.order_hash}
                  data-order-hash={o.order_hash}
                  className="border-t border-stone-100 align-top"
                >
                  <td className="py-2">#{o.lot_id}</td>
                  <td className={o.side === BUY ? "text-leaf-700" : "text-red-700"}>
                    {o.side === BUY ? "Al" : "Sat"}
                  </td>
                  <td className="tabular-nums">{formatSimPerKg(o.price_per_gram)}</td>
                  <td className="tabular-nums">{formatKg(o.remaining)}</td>
                  <td className="tabular-nums">{formatKg(o.settled)}</td>
                  <td>
                    <Badge tone={o.status === "open" ? "blue" : "amber"}>{STATUS[o.status]}</Badge>
                    {o.post_only && <span className="ml-1 text-xs text-stone-400">maker</span>}
                  </td>
                  <td className="space-x-2 py-2 text-right">
                    <EngineCancel order={o} />
                    <TxButton
                      variant="secondary"
                      flowId={`spot-cancel:${o.order_hash}`}
                      steps={() => [
                        txStep("Zincirde iptal", {
                          ...contracts.spot,
                          functionName: "cancel",
                          args: [orderTuple(fromApiOrder(o))],
                        }),
                      ]}
                    >
                      Zincirde iptal
                    </TxButton>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </div>
  );
}
