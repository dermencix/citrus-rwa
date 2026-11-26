/**
 * Limit order entry (M7.5, ADR-0009): approvals as transactions when needed, then an EIP-712
 * signature (no transaction) and the API. There are no market orders: "best price" fills the price
 * field with the best opposite price, and (M8.4) the "now" shortcut sends a marketable limit order
 * for today and cancels its rest at once (lib/marketable.ts).
 */
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type Address, formatUnits } from "viem";
import { useConfig, useConnection, useReadContract } from "wagmi";
import { signTypedData } from "wagmi/actions";

import { api, type S, unwrap } from "../../lib/api";
import { useApiSession } from "../../lib/apiSession";
import { useAppConfig, useContracts } from "../../lib/config";
import { explainError } from "../../lib/errors";
import {
  DEFAULT_CAP_BPS,
  marketableLimit,
  parseCapPercent,
  runShortcut,
  type ShortcutResult,
} from "../../lib/marketable";
import { EXCHANGE_KEY, useExchangeFee, useLot, useMySpotOrders, useSpotFills } from "../../lib/queries";
import {
  BUY,
  MIN_ORDER_GRAMS,
  ORDER_TYPES,
  SELL,
  type Side,
  type SpotOrder,
  buyCost,
  buyNeed,
  newSalt,
  orderDomain,
  parsePricePerKg,
  sellNeed,
  toApiOrder,
} from "../../lib/spotOrder";
import { useSimCalendar } from "../../lib/time";
import { allowanceAtLeast, approvedForAll } from "../../lib/txChecks";
import { GRAMS_PER_KG, formatKg, formatSim, parseKgToGrams } from "../../lib/units";
import { useSignIn } from "../../lib/useSignIn";
import { txStep } from "../../lib/useTx";
import { TxButton } from "../TxButton";
import { Field } from "../ui";

const ZERO: Address = "0x0000000000000000000000000000000000000000";

function tryParse<T>(fn: () => T): [T | undefined, string | undefined] {
  try {
    return [fn(), undefined];
  } catch (e) {
    return [undefined, e instanceof Error ? e.message : String(e)];
  }
}

/** wei per gram -> "26,5" (SIM/kg) for the price field. */
function priceText(weiPerGram: string): string {
  return formatUnits(BigInt(weiPerGram) * GRAMS_PER_KG, 18).replace(".", ",");
}

/** What the shortcut did, in one line. */
function shortcutText(r: Exclude<ShortcutResult, { stage: "session" }>): string {
  const parts = [];
  if (r.filled > 0n) parts.push(`Eşleşti: ${formatKg(r.filled)} (uzlaşma bekleniyor)`);
  else parts.push("Sınır fiyatta eşleşen olmadı");
  if (r.stage === "done" && r.cancelled > 0n) parts.push(`Kalan ${formatKg(r.cancelled)} iptal edildi`);
  return parts.join(" · ");
}

/** What the engine did with the order, from its events. */
function outcome(events: Record<string, unknown>[]): string {
  const filled = events
    .filter((e) => e.type === "filled")
    .reduce((sum, e) => sum + BigInt(String(e.amount)), 0n);
  const rested = events.find((e) => e.type === "rested");
  const cancelled = events.find((e) => e.type === "cancelled");
  const parts = [];
  if (filled > 0n) parts.push(`Eşleşti: ${formatKg(filled)} (uzlaşma bekleniyor)`);
  if (rested) parts.push(`Deftere yazıldı: ${formatKg(BigInt(String(rested.remaining)))}`);
  if (cancelled) parts.push("Kalan kendi emrinize denk geldiği için iptal edildi");
  return parts.join(" · ") || "Emir alındı";
}

export function OrderForm({ lotId, book }: { lotId: number; book: S["SpotBookOut"] | null | undefined }) {
  const { address } = useConnection();
  const wagmiConfig = useConfig();
  const { config } = useAppConfig();
  const contracts = useContracts();
  const queryClient = useQueryClient();
  const lot = useLot(lotId);
  const { today } = useSimCalendar();
  const openOrders = useMySpotOrders(address?.toLowerCase());
  const myFills = useSpotFills({ trader: address?.toLowerCase() });
  const fee = useExchangeFee();
  const feeBps = fee.data ? BigInt(fee.data.fee_bps) : undefined;

  const [side, setSide] = useState<Side>(BUY);
  const [price, setPrice] = useState("");
  const [kg, setKg] = useState("");
  const [until, setUntil] = useState("");
  const [postOnly, setPostOnly] = useState(false);
  const [mode, setMode] = useState<"limit" | "now">("limit");
  const [capText, setCapText] = useState(String(Number(DEFAULT_CAP_BPS) / 100));
  const [rest, setRest] = useState<{ orderHash: string; resting: bigint } | null>(null);
  const session = useApiSession();
  const { signIn } = useSignIn();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const owner = address ?? ZERO;
  const { data: epoch } = useReadContract({
    ...contracts.spot,
    functionName: "epoch",
    args: [owner],
    query: { enabled: Boolean(address) },
  });
  const { data: allowance } = useReadContract({
    ...contracts.sim,
    functionName: "allowance",
    args: [owner, contracts.spot.address],
    query: { enabled: Boolean(address) },
  });
  const { data: lotApproved } = useReadContract({
    ...contracts.harvest,
    functionName: "isApprovedForAll",
    args: [owner, contracts.spot.address],
    query: { enabled: Boolean(address) },
  });

  const best = side === BUY ? book?.asks[0] : book?.bids[0];
  const [capBps, capError] =
    mode === "now" ? tryParse(() => parseCapPercent(capText)) : [undefined, undefined];
  const [limitPrice, limitError] =
    mode === "now" && best && capBps !== undefined
      ? tryParse(() => marketableLimit(BigInt(best.price_per_gram), side, capBps))
      : [undefined, undefined];
  const [typedPrice, priceError] =
    mode === "limit" && price ? tryParse(() => parsePricePerKg(price)) : [undefined, undefined];
  const pricePerGram = mode === "now" ? limitPrice : typedPrice;
  const [amount, amountError] = kg ? tryParse(() => parseKgToGrams(kg)) : [undefined, undefined];
  const expiry = lot.data?.expiry_day;
  // The shortcut's order lives for today only: a rest that could not be cancelled expires tonight.
  const validUntil = mode === "now" ? today : until ? Number(until) : (expiry ?? today);
  const tooSmall = amount !== undefined && amount < MIN_ORDER_GRAMS;
  const badUntil = !Number.isInteger(validUntil) || validUntil < today;

  const opens = openOrders.data ?? [];
  const fills = myFills.data ?? [];
  const need =
    address && amount && pricePerGram && feeBps !== undefined
      ? side === BUY
        ? buyNeed(address, opens, fills, amount, pricePerGram, feeBps)
        : sellNeed(address, BigInt(lotId), opens, fills, amount)
      : undefined;
  const held = BigInt(lot.data?.holders.find((h) => h.account === address?.toLowerCase())?.balance ?? 0);
  const shortOfLots = side === SELL && need !== undefined && held < need;
  const needsApproval =
    need !== undefined && (side === BUY ? (allowance ?? 0n) < need : lotApproved !== true);
  const invalid =
    !address ||
    !amount ||
    !pricePerGram ||
    feeBps === undefined ||
    tooSmall ||
    badUntil ||
    epoch === undefined ||
    shortOfLots;

  const total = amount && pricePerGram ? amount * pricePerGram : undefined;

  async function sign() {
    if (!address || !amount || !pricePerGram || epoch === undefined) throw new Error("form incomplete");
    const order: SpotOrder = {
      trader: address,
      side,
      lotId: BigInt(lotId),
      amount,
      pricePerGram,
      validUntilDay: validUntil,
      epoch,
      salt: newSalt(),
      postOnly: mode === "limit" && postOnly,
    };
    const signature = await signTypedData(wagmiConfig, {
      domain: orderDomain(config.chain_id, contracts.spot.address),
      types: ORDER_TYPES,
      primaryType: "Order",
      message: order,
    });
    return { order, signature };
  }

  const place = (signed: { order: SpotOrder; signature: string }) =>
    unwrap(
      api.POST("/exchange/orders", {
        body: { order: toApiOrder(signed.order), signature: signed.signature },
      }),
    );

  const cancel = async (orderHash: string) => {
    await unwrap(
      api.POST("/exchange/orders/{order_hash}/cancel", { params: { path: { order_hash: orderHash } } }),
    );
  };

  /** The engine cancel needs a SIWE session: open one first if there is none. */
  async function ensureSession() {
    try {
      await session.ensure();
    } catch {
      await signIn();
      await session.ensure();
    }
  }

  async function cancelRest() {
    if (!rest) return;
    setBusy(true);
    try {
      await ensureSession();
      await cancel(rest.orderHash);
      setResult({ ok: true, text: `Kalan ${formatKg(rest.resting)} iptal edildi` });
      setRest(null);
    } catch (e) {
      setResult({ ok: false, text: `Kalan hâlâ defterde: ${explainError(e).message}` });
    } finally {
      setBusy(false);
      await queryClient.invalidateQueries({ queryKey: EXCHANGE_KEY });
    }
  }

  async function signAndSend() {
    if (!address || !amount || !pricePerGram || epoch === undefined) return;
    setBusy(true);
    setResult(null);
    setRest(null);
    try {
      if (mode === "now") {
        const r = await runShortcut({
          ensureSession,
          sign,
          place: (signed) => place(signed as { order: SpotOrder; signature: string }),
          cancel,
        });
        if (r.stage === "session") {
          setResult({
            ok: false,
            text: `Kısayol için oturum (SIWE) gerekir: ${explainError(r.error).message}`,
          });
        } else if (r.stage === "rest") {
          setRest({ orderHash: r.orderHash, resting: r.resting });
          setResult({
            ok: false,
            text: `${shortcutText(r)} · Kalan ${formatKg(r.resting)} defterde bekliyor (bugün sonuna kadar); iptal edilemedi: ${explainError(r.error).message}`,
          });
        } else {
          setResult({ ok: true, text: shortcutText(r) });
          setKg("");
        }
        return;
      }
      const placed = await place(await sign());
      setResult({ ok: true, text: outcome(placed.events) });
      setKg("");
    } catch (e) {
      setResult({ ok: false, text: explainError(e).message });
    } finally {
      setBusy(false);
      await queryClient.invalidateQueries({ queryKey: EXCHANGE_KEY });
    }
  }

  return (
    <div className="space-y-3" data-testid="order-form">
      <div className="flex gap-2" role="group" aria-label="Yön">
        {([BUY, SELL] as const).map((s) => (
          <button
            key={s}
            type="button"
            className={`btn flex-1 ${side === s ? (s === BUY ? "btn-primary" : "bg-red-600 text-white") : "btn-secondary"}`}
            aria-pressed={side === s}
            onClick={() => setSide(s)}
          >
            {s === BUY ? "Al" : "Sat"}
          </button>
        ))}
      </div>
      <div className="flex gap-2" role="group" aria-label="Emir şekli">
        {(
          [
            ["limit", "Limit emir"],
            ["now", "Hemen (kısayol)"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={mode === key}
            className={`btn flex-1 py-1 text-xs ${mode === key ? "btn-primary" : "btn-secondary"}`}
            onClick={() => setMode(key)}
          >
            {label}
          </button>
        ))}
      </div>
      {mode === "now" ? (
        <>
          <Field label="Kayma sınırı (%)" hint="En iyi karşı fiyattan en çok bu kadar uzağa (en çok %10)">
            <input
              className="input"
              value={capText}
              onChange={(e) => setCapText(e.target.value)}
              aria-label="Kayma sınırı (%)"
            />
          </Field>
          {capError && <p className="text-xs text-red-600">{capError}</p>}
          <p className="text-xs text-stone-600" data-testid="shortcut-limit">
            {!best
              ? "Karşı tarafta emir yok: kısayol kullanılamaz."
              : limitPrice !== undefined
                ? `Sınır fiyat: ${priceText(limitPrice.toString())} SIM/kg (en iyi ${priceText(best.price_per_gram)}, kayma sınırı %${capText.replace(".", ",")})`
                : limitError}
          </p>
          <p className="text-xs text-stone-500">
            Kısayol bir emir türü değildir: bu sınır fiyatla yalnızca bugün geçerli bir limit emir imzalanır,
            eşleşmeyen kalan hemen motorda iptal edilir. İptal için oturum (SIWE) açılır.
          </p>
        </>
      ) : (
        <>
          <Field
            label="Fiyat (SIM/kg)"
            hint={
              <button
                type="button"
                className="text-brand-700 disabled:text-stone-400"
                disabled={!best}
                onClick={() => best && setPrice(priceText(best.price_per_gram))}
              >
                {best ? `En iyi karşı fiyat: ${priceText(best.price_per_gram)}` : "Karşı tarafta emir yok"}
              </button>
            }
          >
            <input
              className="input"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              aria-label="Fiyat (SIM/kg)"
            />
          </Field>
          {priceError && <p className="text-xs text-red-600">{priceError}</p>}
        </>
      )}
      <Field label="Miktar (kg)" hint="En az 1 kg">
        <input
          className="input"
          value={kg}
          onChange={(e) => setKg(e.target.value)}
          aria-label="Miktar (kg)"
        />
      </Field>
      {(amountError || tooSmall) && <p className="text-xs text-red-600">{amountError ?? "En az 1 kg"}</p>}
      {mode === "limit" && (
        <>
          <Field
            label="Son gün"
            hint={expiry !== undefined ? `Boş bırakılırsa partinin son günü (${expiry})` : undefined}
          >
            <input
              className="input"
              value={until}
              placeholder={expiry !== undefined ? String(expiry) : ""}
              onChange={(e) => setUntil(e.target.value)}
              aria-label="Son gün"
            />
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={postOnly} onChange={(e) => setPostOnly(e.target.checked)} />
            Yalnızca deftere yaz (hemen eşleşecekse reddedilir; komisyon ödemezsiniz)
          </label>
        </>
      )}

      {total !== undefined && feeBps !== undefined && (
        <p className="text-xs text-stone-500" data-testid="order-fee">
          Tutar: {formatSim(total)}
          {side === BUY
            ? ` · alıcı taker olursa en çok %${Number(feeBps) / 100} komisyon: ${formatSim(buyCost(total, feeBps) - total)}`
            : ` · satıcı taker olursa gelirden %${Number(feeBps) / 100} komisyon kesilir`}
        </p>
      )}
      {shortOfLots && (
        <p className="text-xs text-red-600">Parti bakiyeniz açık satışlarınızı ve bu emri karşılamıyor.</p>
      )}

      {needsApproval && need !== undefined ? (
        <TxButton
          flowId={`spot-approve:${lotId}:${side}`}
          disabled={invalid}
          steps={() => [
            side === BUY
              ? txStep(
                  "Borsaya SIM onayı",
                  { ...contracts.sim, functionName: "approve", args: [contracts.spot.address, need] },
                  { alreadyDone: allowanceAtLeast(contracts.sim, contracts.spot.address, need) },
                )
              : txStep(
                  "Borsaya ürün onayı",
                  {
                    ...contracts.harvest,
                    functionName: "setApprovalForAll",
                    args: [contracts.spot.address, true],
                  },
                  { alreadyDone: approvedForAll(contracts.harvest, contracts.spot.address) },
                ),
          ]}
        >
          {side === BUY ? `SIM onayı ver (${formatSim(need)})` : "Borsaya ürün onayı ver"}
        </TxButton>
      ) : (
        <button
          type="button"
          className="btn btn-primary w-full"
          disabled={invalid || busy}
          onClick={() => void signAndSend()}
        >
          {busy
            ? "İmzalanıyor…"
            : mode === "now"
              ? side === BUY
                ? "Hemen al"
                : "Hemen sat"
              : "İmzala ve gönder"}
        </button>
      )}
      {rest && (
        <button
          type="button"
          className="btn btn-secondary w-full"
          disabled={busy}
          onClick={() => void cancelRest()}
        >
          Kalanı iptal et ({formatKg(rest.resting)})
        </button>
      )}
      {result && (
        <p
          role="status"
          data-order-result={result.ok ? "ok" : "error"}
          className={`text-sm ${result.ok ? "text-leaf-700" : "text-red-600"}`}
        >
          {result.text}
        </p>
      )}
      <p className="text-xs text-stone-400">
        İmza bir işlem değildir; emir, motor eşleştirip operatör zincire gönderene kadar cüzdanınızda hiçbir
        şey değiştirmez.
      </p>
    </div>
  );
}
