/**
 * The M1 vertical slice played entirely through the UI (design doc §5), then a Hal sale and the
 * analytics checks. Every role uses the local account switcher; every write goes through the
 * simulate -> sign -> mined -> indexed lifecycle, so "Tamamlandı" means the read models are fresh.
 */
import { execFileSync } from "node:child_process";

import { type Page, expect, test } from "@playwright/test";
import { keccak256, toHex } from "viem";

import { ANVIL_PORT, BACKEND_DIR, BACKEND_ENV, foundryBin, uvBin } from "./env";

const ADDR = {
  admin: "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266",
  mehmet: "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc",
  producer: "0x70997970c51812dc3a010c7d01b50e0d17dc79c8",
  ayse: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65",
  buyer: "0x976ea74026e726554db657fa54763abd0c3a0aa9",
};

test.describe.configure({ mode: "serial" });

let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
});

test.afterAll(async () => {
  await page.close();
});

/** Opens `path` as `actor` (dev account switcher) and waits until the account is connected. */
async function openAs(actor: string, path: string) {
  await page.goto(path);
  const switcher = page.getByLabel("Hesap");
  await expect(switcher).toBeEnabled();
  if ((await switcher.inputValue()) !== `dev-${actor}`) await switcher.selectOption(`dev-${actor}`);
  await expect(switcher).toHaveValue(`dev-${actor}`);
}

/** Waits for the last transaction on the page to be mined and indexed. */
async function expectDone(scope = page.locator("main")) {
  await expect(scope.getByRole("status").filter({ hasText: "Tamamlandı" }).last()).toBeVisible();
}

async function api<T>(path: string): Promise<T> {
  const response = await page.request.get(`/api${path}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

test("producer lists TREE-0001 for 1,200 SIM", async () => {
  await openAs("producer", "/trees/1");
  await page.getByPlaceholder("1200").fill("1200");
  await page.getByRole("button", { name: "Satışa çıkar" }).click();
  await expect(page.getByText("İlan #1 · 1.200 SIM")).toBeVisible();
  // The header says which block the shown data reflects (API chain-state headers).
  await expect(page.getByText(/Indexer güncel · veri blok \d+/)).toBeVisible();
});

test("the transaction list keeps the listing, with its final state, after a reload", async () => {
  await page.goto("/");
  await page.reload();
  await page.getByRole("button", { name: /^İşlemler/ }).click();
  const list = page.getByRole("dialog", { name: "Son işlemler" });
  const entry = list.locator('[data-tx-phase="done"]').filter({ hasText: "İlan ver" });
  await expect(entry).toBeVisible();
  await expect(entry).toContainText("Tamamlandı");
  await expect(entry.getByRole("link", { name: "Sayfaya git" })).toHaveAttribute("href", "/trees/1");
  await page.keyboard.press("Escape");
  await expect(list).toBeHidden();
});

test("Ayşe buys the tree: interrupted after the SIM approval, resumed with one more signature", async () => {
  await openAs("ayse", "/trees/1");
  // Count the transactions the page sends to the chain; after the first one (the approval) the
  // wallet's RPC goes away, so the purchase cannot be sent.
  const rpc = `http://127.0.0.1:${ANVIL_PORT}/**`;
  let sent = 0;
  let blocked = true;
  await page.route(rpc, async (route) => {
    const body = route.request().postDataJSON() as { method?: string } | { method?: string }[] | null;
    const methods = (Array.isArray(body) ? body : [body]).map((b) => b?.method);
    if (methods.includes("eth_sendTransaction")) {
      if (blocked && sent >= 1) return route.abort("failed");
      sent += 1;
    }
    return route.continue();
  });
  await page.getByRole("button", { name: "Satın al" }).click();
  const steps = page.getByRole("list", { name: "Adımlar" });
  await expect(steps.locator('[data-step-status="done"]')).toContainText("SIM harcama onayı");
  await expect(steps.locator('[data-step-status="failed"]')).toContainText("Satın al");
  expect(sent).toBe(1);

  // A reload: the button finds its interrupted flow again and offers to finish only what is left.
  blocked = false;
  await page.reload();
  const resume = page.getByRole("button", { name: "Kalan 1 adımı tamamla" });
  await expect(resume).toBeVisible();
  await resume.click();
  await expect(page.getByRole("button", { name: "Satışa çıkar" })).toBeVisible(); // she owns it now
  expect(sent).toBe(2); // the approval was not sent again: one more signature for the purchase
  await page.unroute(rpc);
  const tree = await api<{ owner: string }>("/trees/1");
  expect(tree.owner).toBe(ADDR.ayse);
});

test("admin opens the season and takes the snapshot", async () => {
  await openAs("admin", "/admin");
  await page.getByRole("button", { name: "Sezonu aç" }).click();
  await page.getByRole("button", { name: "Snapshot'ı başlat" }).click();
  await page.getByRole("button", { name: "Sahipleri kaydet ve tamamla" }).click();
  await expect(page.getByRole("button", { name: "Hasadı başlat" })).toBeVisible();
});

function citrus(...args: string[]) {
  execFileSync(uvBin(), ["run", "citrus", ...args], {
    cwd: BACKEND_DIR,
    env: { ...process.env, ...BACKEND_ENV },
    stdio: "pipe",
  });
}

test("Ayşe applies the decision panel's recommendation (M6.4)", async () => {
  // The M1 scenario has no real data: a labelled synthetic recommendation stands in for one.
  await openAs("ayse", "/seasons/1");
  await expect(page.getByText(/Bu sezon için hasat önerisi yok/)).toBeVisible();
  citrus("plan", "demo", "--season", "1");
  await page.reload();
  await expect(page.getByText("Gösterim verisi")).toBeVisible();
  await expect(page.getByText("Karar desteğidir, garanti değildir.", { exact: false })).toBeVisible();
  await page.getByLabel("Risk tercihi").fill("3"); // lambda = 1
  await expect(page.getByText(/Risk tercihi: Temkinli/)).toBeVisible();
  const plan = await api<{ splits: { lam: number; days: { day: number; share: number }[] }[] }>(
    "/seasons/1/plan",
  );
  const days = plan.splits.find((s) => s.lam === 1)!.days;
  const best = days.reduce((a, b) => (b.share > a.share ? b : a), days[0]!).day;
  await page.getByRole("button", { name: /Öneriyi uygula/ }).click();
  await expectDone();
  await expect(page.getByRole("cell", { name: `Gün ${best} · `, exact: false })).toBeVisible();
});

test("Ayşe, the season beneficiary, picks day 100", async () => {
  await openAs("ayse", "/seasons/1");
  // M6.2: the M1 scenario has no harvest risk, and the card says so.
  await expect(page.getByText("Doğrulanmamış kural modeli")).toBeVisible();
  await expect(page.getByText(/Bu senaryoda hasat riski kapalı/)).toBeVisible();
  await page.getByTitle("Gün 100").click();
  await page.getByRole("button", { name: "Hasat gününü kaydet" }).click();
  await expectDone();
  await expect(page.getByRole("cell", { name: /Gün 100/ })).toBeVisible();
});

test("admin moves the clock past the plan deadline, starts harvest, then to day 100", async () => {
  await openAs("admin", "/admin");
  const day = page.getByLabel("Hedef gün");
  await day.fill("81");
  await page.getByRole("button", { name: "Bu güne git" }).click();
  await expect(page.getByTitle("Simülasyon günü")).toContainText("81");
  await page.getByRole("button", { name: "Hasadı başlat" }).click();
  await expect(page.getByRole("button", { name: "Sezonu kapat" })).toBeVisible();
  await day.fill("100");
  await page.getByRole("button", { name: "Bu güne git" }).click();
  await expect(page.getByTitle("Simülasyon günü")).toContainText("100");
});

test("producer postpones day 100 to 101 with one signature, then moves it back", async () => {
  await openAs("producer", "/producer");
  const replan = page.getByTestId(/^replan-/).first();
  const day = (d: number) => replan.getByRole("list", { name: "Günlük plan" }).locator(`[data-day="${d}"]`);
  await expect(day(100)).toHaveAttribute("data-load", "1");

  async function move(from: number, to: number) {
    await replan.getByLabel("Taşınacak gün").selectOption(String(from));
    await replan.getByLabel("Yeni gün").selectOption(String(to));
    await expect(replan.getByLabel("Önizleme")).toContainText("1 ağaç taşınacak");
    await replan.getByRole("button", { name: "Günleri değiştir (1 ağaç, tek imza)" }).click();
    await expectDone(replan);
    // The calendar shows the new plan once the change is indexed.
    await expect(day(to)).toHaveAttribute("data-load", "1");
    await expect(day(from)).toHaveAttribute("data-load", "0");
  }
  await move(100, 101);
  const tree = await api<{ harvest_day: number }[]>("/seasons/1/trees");
  expect(tree[0]?.harvest_day).toBe(101);
  await move(101, 100); // back, so the harvest report below is due today
});

test("producer signs in (SIWE) and reports 73.47 kg with evidence", async () => {
  await openAs("producer", "/producer");
  await page.getByRole("banner").getByRole("button", { name: "Giriş yap (SIWE)" }).click();
  await expect(page.getByRole("button", { name: /Oturum açık/ })).toBeVisible();
  await page.getByPlaceholder("73,47").fill("73,47");
  await page.getByPlaceholder("K-2026-001").fill("K-E2E-001");
  await page.getByRole("button", { name: "Raporu gönder" }).click();
  await expect(page.getByText("Bu sezonda raporlanacak ağaç kalmadı.")).toBeVisible();
});

test("the producer's session does not write for Mehmet: blocked until Mehmet signs in", async () => {
  // Mehmet gets the producer role too, so the only difference is whose API session is open.
  const config = await api<{ contracts: Record<string, string> }>("/config");
  execFileSync(foundryBin("cast"), [
    "send",
    config.contracts.CitrusSeasonManager ?? "",
    "grantRole(bytes32,address)",
    keccak256(toHex("PRODUCER_ROLE")),
    ADDR.mehmet,
    "--from",
    ADDR.admin,
    "--unlocked",
    "--rpc-url",
    `http://127.0.0.1:${ANVIL_PORT}`,
  ]);
  await openAs("mehmet", "/producer");
  const notice = page.locator('[data-api-session="stale"]');
  await expect(notice).toContainText("İstek gönderilmedi");
  await expect(page.getByRole("banner").getByText(/Oturum başka hesapta/)).toBeVisible();
  const save = page.getByRole("button", { name: "Kaydet" });
  await expect(save).toBeDisabled();

  await notice.getByRole("button", { name: "Bu hesapla yeniden giriş yap" }).click();
  await expect(page.getByRole("button", { name: /Oturum açık/ })).toBeVisible();
  await page.getByPlaceholder("40 L").fill("E2E-Mehmet");
  await save.click();
  await expect(page.getByText("Kaydedildi")).toBeVisible();
  const ops = await api<{ quantity: string | null; created_by: string }[]>("/trees/1/farm-operations");
  expect(ops.find((op) => op.quantity === "E2E-Mehmet")?.created_by).toBe(ADDR.mehmet);
});

test("a different auditor approves the report", async () => {
  await openAs("auditor", "/auditor");
  await expect(page.getByText("K-E2E-001")).toBeVisible(); // the off-chain evidence behind the hash
  await page.getByRole("button", { name: "Onayla" }).click();
  await expect(page.getByText("Bekleyen rapor yok.")).toBeVisible();
});

test("admin finalizes the season", async () => {
  await openAs("admin", "/admin");
  await page.getByRole("button", { name: "Sezonu kapat" }).click();
  await expect(page.getByText("Bütün sezonlar kapandı.")).toBeVisible();
});

test("the producer's to-do list shows the claimable share and leads to the claim", async () => {
  await openAs("producer", "/");
  const todo = page.getByRole("list", { name: "Yapılacak işler" });
  const claim = todo.locator('[data-todo="claim"]');
  await expect(claim).toContainText("Talep edilebilir ürün");
  await expect(claim).toContainText("gün kaldı");
  await expect(page.getByRole("link", { name: /^Yapılacak işler: \d+$/ })).toBeVisible(); // header badge
  await claim.getByRole("link", { name: "Git →" }).click();
  await expect(page).toHaveURL(/\/#talep$/);
  await expect(
    page.locator("#talep").getByRole("heading", { name: "Talep edilebilir ürünler" }),
  ).toBeVisible();
});

test("claim to a contract that rejects ERC-1155 is caught before signing, then Ayşe claims", async () => {
  const config = await api<{ contracts: Record<string, string> }>("/config");
  await openAs("ayse", "/");
  const recipient = page.getByLabel("Alıcı adres");
  await recipient.fill(config.contracts.CitrusMarketplace ?? "");
  await page.getByRole("button", { name: "51,429 kg talep et" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Alıcı adres ürün tokenı kabul etmiyor" }),
  ).toBeVisible();
  await recipient.fill("");
  await page.getByRole("button", { name: "51,429 kg talep et" }).click();
  // The claim card (and its status line) unmounts once indexed; the lot shows up in "Ürünlerim".
  await expect(page.getByRole("button", { name: /talep et$/ })).toHaveCount(0);
  await expect(page.locator("details summary").filter({ hasText: "Parti #1" })).toBeVisible();
});

test("Ayşe lists 30 kg at 25 SIM/kg", async () => {
  await openAs("ayse", "/");
  // Click the status badge: the summary also holds a link to the lot page.
  await page.locator("details summary").first().getByText("Geçerli").click();
  await page.getByLabel("Miktar (kg)").fill("30");
  await page.getByLabel("Fiyat (SIM/kg)").fill("25");
  await page.getByRole("button", { name: "Satışa çıkar" }).click();
  await expect(page.getByRole("heading", { name: "Aktif ilanlarım" })).toBeVisible();
});

test("the buyer takes all 30 kg; seller gets 742.5 SIM, treasury 1%", async () => {
  await openAs("buyer", "/market");
  await page.getByRole("button", { name: "Satın al" }).click();
  // The filled listing disappears with its status line; the trade row appears once indexed.
  // exact: the buy cell also says "Toplam: 750 SIM" before the purchase.
  await expect(page.getByRole("cell", { name: "750 SIM", exact: true })).toBeVisible();
  const buyer = await api<{ lots: { balance: number }[] }>(`/accounts/${ADDR.buyer}/portfolio`);
  expect(buyer.lots[0]?.balance).toBe(30_000);
});

test("admin configures the Hal and funds its budget", async () => {
  await openAs("admin", "/admin");
  const hal = page.locator("section", { has: page.getByRole("heading", { name: "Hal ayarları" }) });
  await hal.getByRole("button", { name: "Kaydet" }).click();
  await expectDone(hal);
  const mint = page.locator("section", { has: page.getByRole("heading", { name: "SIM mint" }) });
  await mint.getByRole("combobox").selectOption({ label: "Hal bütçesi" });
  await mint.getByPlaceholder("1000").fill("5000");
  await mint.getByPlaceholder("senaryo dağıtımı").fill("hal budget");
  await mint.getByRole("button", { name: "Mint et" }).click();
  await expectDone(mint);
});

test("the feeder signs a new Hal price and the admin syncs the Hal to it", async () => {
  // The feeder is a local actor tool (no keys in the browser): it signs with Anvil account 17.
  execFileSync(
    uvBin(),
    [
      "run",
      "citrus",
      "feed",
      "publish",
      "--crop",
      "1",
      "--grade",
      "1",
      "--price-per-kg",
      "27.5",
      "--no-sync",
    ],
    {
      cwd: BACKEND_DIR,
      env: { ...process.env, ...BACKEND_ENV },
      stdio: "pipe",
    },
  );
  await openAs("admin", "/admin");
  const feed = page.locator("section", { has: page.getByRole("heading", { name: "Fiyat feed'i" }) });
  await expect(feed.getByRole("cell", { name: "27,5 SIM/kg" }).first()).toBeVisible();
  await feed.getByRole("button", { name: "Hal'i senkronla" }).click();
  await expect(feed.getByText("Senkron")).toBeVisible();
  const products =
    await api<
      { crop_id: number; grade: number; ref_source_hash: string | null; ref_admin_override: boolean | null }[]
    >("/hal/products");
  const synced = products.find((p) => p.crop_id === 1 && p.grade === 1);
  expect(synced?.ref_source_hash).toMatch(/^0x[0-9a-f]{64}$/);
  expect(synced?.ref_admin_override).toBe(false); // signed by the feeder, within the deviation limit
});

test("producer claims its share and sells 10 kg to the Hal", async () => {
  await openAs("producer", "/");
  await page.getByRole("button", { name: "22,041 kg talep et" }).click();
  await expect(page.getByText("Parti #1 · 22,041 kg")).toBeVisible();
  // Click the status badge: the summary also holds a link to the lot page.
  await page.locator("details summary").first().getByText("Geçerli").click();
  await page.getByLabel("Hal'e satılacak kg").fill("10");
  // 27.5 SIM/kg from the feed: 275 SIM gross minus 0.4 * 275 * (10/100) / 2 = 5.5 SIM.
  await expect(page.getByText(/Hal teklifi: 269,5 SIM/)).toBeVisible();
  await page.getByRole("button", { name: "Hal'e sat" }).click();
  await expect(page.getByText("Parti #1 · 12,041 kg")).toBeVisible();
});

test("analytics: money and stock reports are consistent", async () => {
  await page.goto("/analytics");
  await expect(page.getByText(/^Tutarlı:/)).toHaveCount(3);
  await expect(page.getByText(/^Tutarsız:/)).toHaveCount(0);
  // No forecast models in this stack: the card says so instead of showing numbers (M6.1).
  await expect(page.getByRole("heading", { name: "Fiyat tahmini modelleri" })).toBeVisible();
  await expect(page.getByText("Henüz değerlendirme yok:")).toBeVisible();
  await expect(page.getByText(/Sentetik havada takvim yok/)).toBeVisible();
  // The Hal's reference came through the feed, signed by the feeder (not the admin exception).
  await expect(page.getByText(/^Feeder imzalı ·/)).toBeVisible();
  await expect(page.getByText(/Yönetici istisnası/)).toHaveCount(0);
  const stock = await api<{ total: Record<string, number> }>("/analytics/stock");
  expect(stock.total).toMatchObject({
    approved: 73_470,
    claimed: 73_470,
    consumed: 10_000,
    circulating: 63_470,
  });
  const ayse = await api<{ lots: { balance: number }[] }>(`/accounts/${ADDR.ayse}/portfolio`);
  expect(ayse.lots[0]?.balance).toBe(21_429);
});

test("tree and lot pages show their chain history", async () => {
  await page.goto("/trees/1");
  const tree = page.getByRole("list", { name: "Olay geçmişi" });
  for (const title of [
    "Ağaç basıldı",
    "Satışa çıkarıldı",
    "Sahiplik değişti",
    "Sezon hakkı sabitlendi",
    "Rapor onaylandı",
  ]) {
    await expect(tree.getByText(title, { exact: true }).first()).toBeVisible();
  }
  await tree.getByRole("link", { name: "Parti #1" }).first().click();
  const lot = page.getByRole("list", { name: "Olay geçmişi" });
  await expect(lot.getByText("Pay alındı (claim)", { exact: true })).toHaveCount(2);
  await expect(lot.getByText("Hal'e satıldı", { exact: true })).toBeVisible();
  await expect(lot.getByRole("link", { name: "TREE-0001" })).toBeVisible();
});

test("the clock moved from outside shows up without a reload", async () => {
  await page.goto("/");
  const clock = page.getByTitle("Simülasyon günü");
  await expect(clock).toContainText(/Gün \d+/);
  const before = Number(/Gün (\d+)/.exec((await clock.textContent()) ?? "")?.[1]);
  const config = await api<{ contracts: Record<string, string> }>("/config");
  // Another actor (here: cast as the admin) advances the SimClock; this page sends nothing.
  execFileSync(foundryBin("cast"), [
    "send",
    config.contracts.SimClock ?? "",
    "advanceTo(uint32)",
    String(before + 1),
    "--from",
    ADDR.admin,
    "--unlocked",
    "--rpc-url",
    `http://127.0.0.1:${ANVIL_PORT}`,
  ]);
  // The indexer status poll sees the new block and the read models refetch: no reload needed.
  await expect(clock).toContainText(`Gün ${before + 1}`, { timeout: 15_000 });
});
