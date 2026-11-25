/**
 * Producer agreements end to end (M11.3, ADR-0013): the admin opens a hybrid season (fee per tree +
 * 70% share) from the form; Ayşe sees the fee in her to-do list and pays it (SIM approval + one
 * payServiceFees); Mehmet does not, and once his tree's report is approved its share goes to the
 * producer. Runs after `terminal`, on the same chain. The report and approval UI is covered by the
 * lifecycle; here they are sent with `cast` so the test stays on what M11 changes.
 */
import { execFileSync } from "node:child_process";

import { type Page, expect, test } from "@playwright/test";
import { keccak256, toHex } from "viem";

import { ANVIL_PORT, foundryBin } from "./env";

const ADDR = {
  admin: "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266",
  producer: "0x70997970c51812dc3a010c7d01b50e0d17dc79c8",
  auditor: "0x3c44cdddb6a900fa2b585dd299e03d12fa4293bc",
  ayse: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65",
  mehmet: "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc",
};
const YEAR = 2027;

test.describe.configure({ mode: "serial" });

let page: Page;
let today = 0;
let seasonId = 0;
let contracts: Record<string, string> = {};

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
});

test.afterAll(async () => {
  await page.close();
});

async function openAs(actor: string, path: string) {
  await page.goto(path);
  const switcher = page.getByLabel("Hesap");
  await expect(switcher).toBeEnabled();
  if ((await switcher.inputValue()) !== `dev-${actor}`) await switcher.selectOption(`dev-${actor}`);
  await expect(switcher).toHaveValue(`dev-${actor}`);
}

async function expectDone(scope = page.locator("main")) {
  await expect(scope.getByRole("status").filter({ hasText: "Tamamlandı" }).last()).toBeVisible();
}

async function api<T>(path: string): Promise<T> {
  const response = await page.request.get(`/api${path}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

/** A transaction from an unlocked Anvil account (the steps this spec does not test through the UI). */
function cast(from: string, contract: string, signature: string, ...args: string[]) {
  execFileSync(foundryBin("cast"), [
    "send",
    contracts[contract] ?? "",
    signature,
    ...args,
    "--from",
    from,
    "--unlocked",
    "--rpc-url",
    `http://127.0.0.1:${ANVIL_PORT}`,
  ]);
}

const card = (title: string) =>
  page.locator("section.card", { has: page.getByRole("heading", { name: title }) });
const treeRow = (label: string) => page.getByRole("row").filter({ hasText: label });

test("admin mints TREE-0002 for Mehmet and opens a hybrid season from the form", async () => {
  contracts = (await api<{ contracts: Record<string, string> }>("/config")).contracts;
  today = (await api<{ day: number }>("/clock")).day;
  cast(ADDR.admin, "CitrusTreeNFT", "mint(address,uint256,uint16)", ADDR.mehmet, "2", "1");
  // The snapshot records the trees the API knows: wait until the indexer has seen the new one.
  await expect
    .poll(async () => (await api<{ tree_id: number; owner: string | null }[]>("/trees")).map((t) => t.owner))
    .toContain(ADDR.mehmet);

  await openAs("admin", "/admin");
  const form = card("Yeni sezon");
  await form.getByLabel("Pazarlama yılı").fill(String(YEAR));
  await form.getByLabel("Pencere başı (gün)").fill(String(today + 5));
  await form.getByLabel("Pencere sonu (gün)").fill(String(today + 10));
  await form.getByLabel("Plan son günü").fill(String(today + 3));
  await form.getByLabel("Üretici sözleşmesi").selectOption("Hybrid");
  // The contract's rules, before signing: a fee-bearing season needs a fee, and a hybrid a share
  // strictly below 100%.
  await expect(form.getByText("Hizmet bedeli sıfırdan büyük olmalı")).toBeVisible();
  await form.getByLabel("Ağaç başına hizmet bedeli (SIM)").fill("50");
  await form.getByLabel("Hak sahibi payı (bps)").fill("10000");
  await expect(form.getByText(/uçlar hariç/)).toBeVisible();
  await expect(form.getByRole("button", { name: "Sezonu aç" })).toBeDisabled();
  await form.getByLabel("Hak sahibi payı (bps)").fill("7000");
  await expect(form.getByRole("button", { name: "Sezonu aç" })).toBeEnabled();
  await form.getByRole("button", { name: "Sezonu aç" }).click();
  await page.getByRole("button", { name: "Snapshot'ı başlat" }).click();
  await page.getByRole("button", { name: "Sahipleri kaydet ve tamamla" }).click();
  await expect(page.getByRole("button", { name: "Hasadı başlat" })).toBeVisible();

  const seasons =
    await api<{ season_id: number; marketing_year: number; agreement: { kind: string } }[]>("/seasons");
  const season = seasons.find((s) => s.marketing_year === YEAR)!;
  expect(season.agreement.kind).toBe("Hybrid");
  seasonId = season.season_id;
});

test("Ayşe's to-do list asks for the fee; she pays it on the season page", async () => {
  await openAs("ayse", "/");
  const todo = page.getByRole("list", { name: "Yapılacak işler" }).locator('[data-todo="pay-fee"]');
  await expect(todo).toContainText("Hizmet bedelini ödeyin");
  await expect(todo).toContainText("1 ağaç · 50 SIM");
  await todo.getByRole("link", { name: "Git →" }).click();
  await expect(page).toHaveURL(new RegExp(`/seasons/${seasonId}$`));

  await expect(page.getByText("Hibrit · ağaç başına 50 SIM + hak sahibi %70, üretici %30")).toBeVisible();
  await expect(treeRow("TREE-0001")).toContainText("Bekliyor");
  const fees = card("Hizmet bedeli");
  await fees.getByRole("button", { name: "Hizmet bedelini öde · 1 ağaç · 50 SIM" }).click();
  // Once indexed the button gives way to the paid notice (no status left to wait for).
  await expect(fees.getByText("Bu sezonun hizmet bedellerinin hepsi ödendi.")).toBeVisible();
  await expect(treeRow("TREE-0001")).toContainText("Ödendi");

  // She also picks her day.
  await page.getByTitle(`Gün ${today + 5}`).click();
  await page.getByRole("button", { name: "Hasat gününü kaydet" }).click();
  await expectDone();

  await openAs("ayse", "/");
  await expect(card("Hizmet bedellerim")).toContainText("toplam ödenen 50 SIM");
  await expect(page.locator('[data-todo="pay-fee"]')).toHaveCount(0);
});

test("Mehmet does not pay; after the deadline his tree is marked unpaid", async () => {
  cast(
    ADDR.mehmet,
    "CitrusSeasonManager",
    "chooseHarvestDay(uint256,uint256,uint32)",
    String(seasonId),
    "2",
    String(today + 6),
  );
  await openAs("mehmet", `/seasons/${seasonId}`);
  await expect(card("Hizmet bedeli").getByRole("button", { name: /Hizmet bedelini öde/ })).toBeEnabled();
  await expect(treeRow("TREE-0002")).toContainText("Bekliyor");

  await openAs("admin", "/admin");
  const day = page.getByLabel("Hedef gün");
  await day.fill(String(today + 4));
  await page.getByRole("button", { name: "Bu güne git" }).click();
  await expect(page.getByTitle("Simülasyon günü")).toContainText(String(today + 4));
  await page.getByRole("button", { name: "Hasadı başlat" }).click();
  await expect(page.getByRole("button", { name: "Sezonu kapat" })).toBeVisible();
  await day.fill(String(today + 6));
  await page.getByRole("button", { name: "Bu güne git" }).click();
  await expect(page.getByTitle("Simülasyon günü")).toContainText(String(today + 6));

  await openAs("mehmet", `/seasons/${seasonId}`);
  await expect(treeRow("TREE-0002")).toContainText("Ödenmedi");
  await expect(card("Hizmet bedeli")).toContainText("Ödeme süresi doldu: 1 ağacın payı");
});

test("on approval Ayşe keeps her 70%; Mehmet's share goes to the producer", async () => {
  for (const tree of ["1", "2"]) {
    const hash = keccak256(toHex(`e2e-fee-${tree}`));
    cast(
      ADDR.producer,
      "CitrusSeasonManager",
      "submitReport(uint256,uint256,uint64,uint8,bytes32)",
      String(seasonId),
      tree,
      "10000",
      "1",
      hash,
    );
  }
  let reports: { report_id: number; tree_id: number }[] = [];
  await expect
    .poll(async () => {
      reports = await api<{ report_id: number; tree_id: number }[]>(`/reports?season=${seasonId}`);
      return reports.length;
    })
    .toBe(2);
  for (const r of reports) {
    cast(ADDR.auditor, "CitrusSeasonManager", "approveReport(uint256)", String(r.report_id));
  }

  await openAs("mehmet", `/seasons/${seasonId}`);
  await expect(treeRow("TREE-0002")).toContainText("El kondu · 7 kg üreticiye");
  await expect(treeRow("TREE-0001")).toContainText("Ödendi");

  const forfeited = reports.find((r) => r.tree_id === 2)!;
  const report = await api<{ beneficiary_grams: number; producer_grams: number; forfeited_grams: number }>(
    `/reports/${forfeited.report_id}`,
  );
  expect(report).toMatchObject({ beneficiary_grams: 0, producer_grams: 10_000, forfeited_grams: 7_000 });
  const paid = await api<{ beneficiary_grams: number; forfeited_grams: number | null }>(
    `/reports/${reports.find((r) => r.tree_id === 1)!.report_id}`,
  );
  expect(paid).toMatchObject({ beneficiary_grams: 7_000, forfeited_grams: null });
  const history = await api<{ event: string }[]>("/trees/2/history");
  expect(history.at(-1)?.event).toBe("ShareForfeited");
});
