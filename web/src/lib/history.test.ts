import { describe as group, expect, it } from "vitest";

import { describe, type HistoryEntry, type Part } from "./history";

const AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65";
const PRODUCER = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8";
const ZERO = "0x" + "00".repeat(20);

const entry = (contract: string, event: string, args: Record<string, unknown>): HistoryEntry => ({
  block_number: 10,
  log_index: 0,
  tx_hash: "0x" + "ab".repeat(32),
  tx_from: PRODUCER,
  day: 3,
  contract,
  event,
  links: { tree_id: null, season_id: null, lot_id: null, report_id: null, listing_id: null },
  args,
});

/** The row as plain text: addresses and links by their value. */
const flat = (parts: Part[]) =>
  parts
    .map((p) => ("text" in p ? p.text : "address" in p ? `<${p.address}>` : `[${p.label}](${p.link})`))
    .join("");

const TREE = { kind: "tree", id: 1 } as const;
const LOT = { kind: "lot", id: 1 } as const;

group("describe", () => {
  it("tree ownership changes name both sides", () => {
    const d = describe(entry("CitrusTreeNFT", "Transfer", { from: PRODUCER, to: AYSE, tokenId: "1" }), TREE);
    expect(d.title).toBe("Sahiplik değişti");
    expect(flat(d.parts)).toBe(`<${PRODUCER}> → <${AYSE}>`);
  });

  it("the season right links the season and its beneficiary", () => {
    const d = describe(
      entry("CitrusSeasonManager", "BeneficiaryRecorded", { seasonId: "2", treeId: "1", beneficiary: AYSE }),
      TREE,
    );
    expect(d.title).toBe("Sezon hakkı sabitlendi");
    expect(flat(d.parts)).toBe(`[Sezon #2](/seasons/2) · hak sahibi <${AYSE}>`);
  });

  it("harvest days: chosen by the holder, or moved by the producer", () => {
    const chosen = describe(
      entry("CitrusSeasonManager", "HarvestDayChosen", { seasonId: "1", day: "120" }),
      TREE,
    );
    expect(flat(chosen.parts)).toBe(`[Sezon #1](/seasons/1) · gün 120 · <${PRODUCER}>`);
    const moved = describe(
      entry("CitrusSeasonManager", "HarvestDaySetByProducer", {
        seasonId: "1",
        previousDay: "120",
        day: "121",
      }),
      TREE,
    );
    expect(flat(moved.parts)).toBe("[Sezon #1](/seasons/1) · gün 120 → gün 121");
    const first = describe(
      entry("CitrusSeasonManager", "HarvestDaySetByProducer", {
        seasonId: "1",
        previousDay: "0",
        day: "121",
      }),
      TREE,
    );
    expect(flat(first.parts)).toBe("[Sezon #1](/seasons/1) · gün 121");
  });

  it("an approved report links the lot it became", () => {
    const d = describe(
      entry("CitrusSeasonManager", "ReportApproved", {
        reportId: "1",
        lotId: "1",
        beneficiaryGrams: "51429",
        producerGrams: "22041",
      }),
      TREE,
    );
    expect(d.tone).toBe("green");
    expect(flat(d.parts)).toBe("Rapor #1 → [Parti #1](/lots/1) · hak sahibi 51,429 kg, üretici 22,041 kg");
  });

  it("in a lot's history a submitted report links its tree", () => {
    const d = describe(
      entry("CitrusSeasonManager", "ReportSubmitted", {
        reportId: "1",
        treeId: "7",
        grams: "73470",
        grade: "1",
      }),
      LOT,
    );
    expect(flat(d.parts)).toBe("Rapor #1 · [TREE-0007](/trees/7) · 73,47 kg · sınıf 1");
  });

  it("claims and ERC-1155 transfers carry the amount", () => {
    const claim = describe(
      entry("CitrusSeasonManager", "Claimed", { lotId: "1", account: AYSE, recipient: AYSE, grams: "51429" }),
      LOT,
    );
    expect(flat(claim.parts)).toBe(`<${AYSE}> · 51,429 kg`);
    const mint = describe(
      entry("CitrusHarvestToken", "TransferSingle", { from: ZERO, to: AYSE, id: "1", value: "51429" }),
      LOT,
    );
    expect(mint.title).toBe("Basıldı");
    const batch = describe(
      entry("CitrusHarvestToken", "TransferBatch", {
        from: AYSE,
        to: PRODUCER,
        ids: ["2", "1"],
        values: ["5", "7000"],
      }),
      LOT,
    );
    expect(flat(batch.parts)).toBe(`<${AYSE}> → <${PRODUCER}> · 7 kg`);
  });

  it("listing prices: per tree in SIM, per kg for lots", () => {
    const args = { listingId: "3", seller: AYSE, amount: "30000", pricePerUnit: (10n ** 15n).toString() };
    expect(flat(describe(entry("CitrusMarketplace", "Listed", args), TREE).parts)).toBe(
      `İlan #3 · <${AYSE}> · 0,001 SIM`,
    );
    expect(flat(describe(entry("CitrusMarketplace", "Listed", args), LOT).parts)).toContain("30 kg");
  });

  it("an unknown event still shows its name", () => {
    expect(describe(entry("CitrusTreeNFT", "Pruned", {}), TREE).title).toBe("CitrusTreeNFT.Pruned");
  });
});
