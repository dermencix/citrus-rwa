/** Turns tree / lot history entries (`GET /trees/{id}/history`, `/lots/{id}/history`) into
 *  timeline rows. Pure, so the wording of every event is unit-tested. */
import type { S } from "./api";
import { formatKg, formatSim, formatSimPerKg } from "./units";

export type HistoryEntry = S["HistoryEntryOut"];
export type Subject = { kind: "tree" | "lot"; id: number };

/** A piece of a row's description; addresses and links are rendered as components. */
export type Part = { text: string } | { address: string } | { link: string; label: string };

export type Described = {
  title: string;
  tone: "brand" | "green" | "amber" | "red" | "neutral";
  parts: Part[];
};

const ZERO = "0x" + "00".repeat(20);

const text = (value: string): Part => ({ text: value });
const address = (value: unknown): Part => ({ address: String(value) });
const tree = (id: unknown): Part => ({ link: `/trees/${id}`, label: `TREE-${String(id).padStart(4, "0")}` });
const lot = (id: unknown): Part => ({ link: `/lots/${id}`, label: `Parti #${id}` });
const season = (id: unknown): Part => ({ link: `/seasons/${id}`, label: `Sezon #${id}` });
const kg = (grams: unknown) => formatKg(BigInt(String(grams)));
const sim = (wei: unknown) => formatSim(String(wei));

/** The amount of this lot in an ERC-1155 batch transfer. */
function batchValue(args: Record<string, unknown>, lotId: number): string {
  const ids = (args.ids as string[] | undefined) ?? [];
  const values = (args.values as string[] | undefined) ?? [];
  return values[ids.indexOf(String(lotId))] ?? "0";
}

function transfer(from: string, to: string, amount: string | null): Described {
  const amountParts = amount === null ? [] : [text(` · ${kg(amount)}`)];
  if (from === ZERO)
    return { title: "Basıldı", tone: "green", parts: [text("→ "), address(to), ...amountParts] };
  if (to === ZERO) return { title: "Yakıldı", tone: "neutral", parts: [address(from), ...amountParts] };
  return {
    title: amount === null ? "Sahiplik değişti" : "Transfer",
    tone: "brand",
    parts: [address(from), text(" → "), address(to), ...amountParts],
  };
}

export function describe(entry: HistoryEntry, subject: Subject): Described {
  const a = entry.args as Record<string, unknown>;
  const listing = `İlan #${String(a.listingId)}`;
  switch (`${entry.contract}.${entry.event}`) {
    case "CitrusTreeNFT.TreeMinted":
      return { title: "Ağaç basıldı", tone: "green", parts: [text("Sahibi "), address(a.to)] };
    case "CitrusTreeNFT.Transfer":
      return transfer(String(a.from), String(a.to), null);
    case "CitrusMarketplace.Listed": {
      const price =
        subject.kind === "tree"
          ? sim(a.pricePerUnit)
          : `${kg(a.amount)} · ${formatSimPerKg(String(a.pricePerUnit))}`;
      return {
        title: "Satışa çıkarıldı",
        tone: "brand",
        parts: [text(`${listing} · `), address(a.seller), text(` · ${price}`)],
      };
    }
    case "CitrusMarketplace.PriceUpdated": {
      const price = subject.kind === "tree" ? sim(a.pricePerUnit) : formatSimPerKg(String(a.pricePerUnit));
      return { title: "Fiyat güncellendi", tone: "neutral", parts: [text(`${listing} · ${price}`)] };
    }
    case "CitrusMarketplace.Cancelled":
      return { title: "İlan kaldırıldı", tone: "neutral", parts: [text(listing)] };
    case "CitrusMarketplace.Purchased": {
      const amount = subject.kind === "lot" ? ` · ${kg(a.amount)}` : "";
      return {
        title: "Satın alındı",
        tone: "brand",
        parts: [
          address(a.seller),
          text(" → "),
          address(a.buyer),
          text(` · ${sim(a.totalPrice)}${amount} · ${listing}`),
        ],
      };
    }
    case "CitrusSeasonManager.BeneficiaryRecorded":
      return {
        title: "Sezon hakkı sabitlendi",
        tone: "green",
        parts: [season(a.seasonId), text(" · hak sahibi "), address(a.beneficiary)],
      };
    case "CitrusSeasonManager.HarvestDayChosen":
      return {
        title: "Hasat günü seçildi",
        tone: "neutral",
        parts: [season(a.seasonId), text(` · gün ${String(a.day)} · `), address(entry.tx_from)],
      };
    case "CitrusSeasonManager.HarvestDaySetByProducer": {
      const previous = String(a.previousDay) === "0" ? "" : `gün ${String(a.previousDay)} → `;
      return {
        title: "Hasat günü üretici tarafından atandı",
        tone: "amber",
        parts: [season(a.seasonId), text(` · ${previous}gün ${String(a.day)}`)],
      };
    }
    case "CitrusSeasonManager.ReportSubmitted":
      return {
        title: "Hasat raporu gönderildi",
        tone: "neutral",
        parts: [
          text(`Rapor #${String(a.reportId)} · `),
          ...(subject.kind === "lot" ? [tree(a.treeId), text(" · ")] : []),
          text(`${kg(a.grams)} · sınıf ${String(a.grade)}`),
        ],
      };
    case "CitrusSeasonManager.ReportApproved":
      return {
        title: "Rapor onaylandı",
        tone: "green",
        parts: [
          text(`Rapor #${String(a.reportId)} → `),
          lot(a.lotId),
          text(` · hak sahibi ${kg(a.beneficiaryGrams)}, üretici ${kg(a.producerGrams)}`),
        ],
      };
    case "CitrusSeasonManager.ReportRejected":
      return { title: "Rapor reddedildi", tone: "red", parts: [text(`Rapor #${String(a.reportId)}`)] };
    case "CitrusHarvestToken.LotCreated":
      return { title: "Parti oluşturuldu", tone: "green", parts: [lot(a.lotId)] };
    case "CitrusSeasonManager.Claimed": {
      const to = String(a.recipient) === String(a.account) ? [] : [text(" → "), address(a.recipient)];
      return {
        title: "Pay alındı (claim)",
        tone: "green",
        parts: [address(a.account), ...to, text(` · ${kg(a.grams)}`)],
      };
    }
    case "CitrusHarvestToken.TransferSingle":
      return transfer(String(a.from), String(a.to), String(a.value));
    case "CitrusHarvestToken.TransferBatch":
      return transfer(String(a.from), String(a.to), batchValue(a, subject.id));
    case "HalBuyer.HalPurchase":
      return {
        title: "Hal'e satıldı",
        tone: "brand",
        parts: [address(a.seller), text(` · ${kg(a.grams)} · ${sim(a.totalPrice)}`)],
      };
    default:
      return { title: `${entry.contract}.${entry.event}`, tone: "neutral", parts: [] };
  }
}
