/**
 * The spot exchange (M7.5) on the lot the lifecycle created: orders are signed in the browser
 * (EIP-712 through the dev accounts), matched by the Rust engine, settled on chain by
 * `citrus settle`, and cancelled three ways (engine, chain, epoch).
 */
import { type Page, expect, test } from "@playwright/test";

const ADDR = {
  ayse: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65",
  mehmet: "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc",
};

test.describe.configure({ mode: "serial" });

let page: Page;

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

async function api<T>(path: string): Promise<T> {
  const response = await page.request.get(`/api${path}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

const form = () => page.getByTestId("order-form");
const myOrders = () => page.getByRole("table", { name: "Açık emirlerim" });

/** Fills the order form and signs; approvals first if the form asks for one. */
async function placeOrder(side: "Al" | "Sat", price: string, kg: string, outcome: RegExp) {
  await form().getByRole("button", { name: side, exact: true }).click();
  await form().getByLabel("Fiyat (SIM/kg)").fill(price);
  await form().getByLabel("Miktar (kg)").fill(kg);
  const approve = form().getByRole("button", { name: /onay(ı)? ver/ });
  if (await approve.isVisible()) {
    await approve.click();
    // Mined and indexed: the form swaps the approval for the signature button.
    await expect(form().getByRole("button", { name: "İmzala ve gönder" })).toBeEnabled();
  }
  await form().getByRole("button", { name: "İmzala ve gönder" }).click();
  await expect(form().locator("[data-order-result]")).toHaveText(outcome);
}

test("the bridge opens lot 1's book and the page goes live", async () => {
  await openAs("ayse", "/borsa?lot=1");
  await expect(page.locator("[data-feed=live]")).toBeVisible();
  await expect(page.getByText("Karşılıklı emir yok")).toBeVisible();
});

test("Ayşe approves the exchange and rests a 5 kg ask at 26 SIM/kg", async () => {
  await placeOrder("Sat", "26", "5", /Deftere yazıldı: 5 kg/);
  await expect(page.getByRole("table", { name: "Satışlar" })).toContainText("26 SIM/kg");
  await expect(myOrders().locator("tbody tr")).toHaveCount(1);
});

test("Mehmet takes it at the best price; the operator settles it on chain", async () => {
  await openAs("mehmet", "/borsa?lot=1");
  await form().getByRole("button", { name: "Al", exact: true }).click();
  await form()
    .getByRole("button", { name: /En iyi karşı fiyat: 26/ })
    .click();
  await form().getByLabel("Miktar (kg)").fill("5");
  // Mehmet has never approved the exchange: value plus the worst-case 1% fee.
  await form()
    .getByRole("button", { name: /SIM onayı ver/ })
    .click();
  await expect(form().getByRole("button", { name: "İmzala ve gönder" })).toBeEnabled();
  await form().getByRole("button", { name: "İmzala ve gönder" }).click();
  await expect(form().locator("[data-order-result]")).toHaveText(/Eşleşti: 5 kg/);

  await page.getByRole("tab", { name: "Dolumlarım" }).click();
  await expect(page.locator("[data-fill-status=settled]")).toHaveCount(1);
  const fills = await api<{ status: string; amount: number; fee_preview: string }[]>(
    `/exchange/fills?trader=${ADDR.mehmet}`,
  );
  expect(fills.map((f) => [f.status, f.amount])).toEqual([["settled", 5_000]]);
  // "Settled" is the operator's word; the balance shows once the indexer has the block too.
  await expect
    .poll(async () => {
      const portfolio = await api<{ lots: { lot_id: number; balance: number }[] }>(
        `/accounts/${ADDR.mehmet}/portfolio`,
      );
      return portfolio.lots.find((l) => l.lot_id === 1)?.balance;
    })
    .toBe(5_000);

  // M7.6.3: the market quality card counts the trade and its settlement time in seconds.
  const quality = page.getByTestId("market-quality");
  await expect(quality).toContainText(/İşlem · hacim\s*1 · 5,0 kg/);
  await expect(quality).toContainText(/Uzlaşma \(p50 \/ p95\)\s*[\d,]+ sn/);

  // M8.2: the price chart has the trade as a day candle (the chart is a canvas; its summary is text).
  await expect(page.getByTestId("price-chart-summary")).toHaveText(
    /1 mum · 1 işlem · 5 kg · son 26,00 SIM\/kg/,
  );
  // M8.3: with one trade an RSI on the candles has no value; the legend says so instead of drawing one.
  await page.getByLabel("Gösterge kaynağı").selectOption("candles");
  await page.getByLabel("RSI", { exact: true }).check();
  await expect(page.getByTestId("indicator-notes")).toContainText(
    "RSI(14): yetersiz geçmiş (1/15 dolu çubuk)",
  );
  await page.getByRole("group", { name: "Görünüm" }).getByRole("button", { name: "İşlemler" }).click();
  await expect(page.getByTestId("price-chart-summary")).toHaveText(/1 işlem, motorun sırasıyla/);
});

test("Ayşe cancels one order in the engine and one on chain", async () => {
  await openAs("ayse", "/borsa?lot=1");
  await placeOrder("Sat", "27", "2", /Deftere yazıldı: 2 kg/);
  await page.getByRole("banner").getByRole("button", { name: "Giriş yap (SIWE)" }).click();
  await expect(page.getByRole("button", { name: /Oturum açık/ })).toBeVisible();
  await myOrders().getByRole("button", { name: "Motorda iptal" }).click();
  await expect(myOrders()).toHaveCount(0);

  await placeOrder("Sat", "28", "2", /Deftere yazıldı: 2 kg/);
  await myOrders().getByRole("button", { name: "Zincirde iptal" }).click();
  // Mined and indexed, then the bridge tells the engine: the order leaves the book.
  await expect(myOrders()).toHaveCount(0);
  const all = await api<{ status: string; cancelled_on_chain: boolean }[]>(
    `/exchange/orders?trader=${ADDR.ayse}&state=all`,
  );
  expect(all.filter((o) => o.cancelled_on_chain).map((o) => o.status)).toEqual(["cancelled"]);
});

test("Ayşe cancels everything on chain with a new epoch, then trades again", async () => {
  await placeOrder("Sat", "29", "2", /Deftere yazıldı: 2 kg/);
  await placeOrder("Sat", "30", "2", /Deftere yazıldı: 2 kg/);
  await expect(myOrders().locator("tbody tr")).toHaveCount(2);
  await page.getByRole("button", { name: "Bütün emirlerimi zincirde iptal et" }).click();
  await expect(myOrders()).toHaveCount(0);
  // The next order carries the new epoch (read from the contract) and is accepted.
  await placeOrder("Sat", "31", "2", /Deftere yazıldı: 2 kg/);
});

test("Mehmet buys 3 kg with the shortcut: 2 kg match, the rest is cancelled (M8.4)", async () => {
  // Ayşe's last order rests: 2 kg at 31 SIM/kg.
  await openAs("mehmet", "/borsa?lot=1");
  await form().getByRole("button", { name: "Hemen (kısayol)" }).click();
  await form().getByRole("button", { name: "Al", exact: true }).click();
  await expect(form().getByTestId("shortcut-limit")).toHaveText(/Sınır fiyat: 31,31 SIM\/kg \(en iyi 31/);
  await form().getByLabel("Miktar (kg)").fill("3");
  const approve = form().getByRole("button", { name: /onay(ı)? ver/ });
  if (await approve.isVisible()) {
    await approve.click();
    await expect(form().getByRole("button", { name: "Hemen al" })).toBeEnabled();
  }
  // The engine cancel needs a session: the shortcut opens one (SIWE) before it signs the order.
  await form().getByRole("button", { name: "Hemen al" }).click();
  await expect(form().locator("[data-order-result]")).toHaveText(
    "Eşleşti: 2 kg (uzlaşma bekleniyor) · Kalan 1 kg iptal edildi",
  );
  await expect(myOrders()).toHaveCount(0); // nothing of Mehmet rests in the book
  const orders = await api<{ status: string; filled: number }[]>(
    `/exchange/orders?trader=${ADDR.mehmet}&state=all`,
  );
  // Its order: 2 kg filled, the rest cancelled in the engine.
  expect(orders.some((o) => o.status === "cancelled" && o.filled === 2_000)).toBe(true);
  // The tape has the match, Mehmet's own row marked.
  await expect(page.getByTestId("trade-tape").locator("tbody tr").first()).toContainText("siz");
});

test("Mehmet's portfolio: the exchange buys at what they cost, fee included (M8.5)", async () => {
  // 5 kg at 26 and 2 kg at 31, both taken: 130 + 1.30 and 62 + 0.62 SIM. Settled and indexed first.
  await expect
    .poll(async () => {
      const body = await api<{ positions: { lot_id: number; held: number; cost: string }[] }>(
        `/accounts/${ADDR.mehmet}/positions`,
      );
      const lot = body.positions.find((p) => p.lot_id === 1);
      return lot ? [lot.held, lot.cost] : null;
    })
    .toEqual([7_000, (193_920n * 10n ** 15n).toString()]);
  await page.getByRole("tab", { name: "Portföyüm" }).click();
  const row = page.getByTestId("positions").locator("[data-position-lot='1']");
  await expect(row).toContainText("7 kg");
  await expect(row).toContainText("193,92 SIM");
  await expect(row).toContainText("ort. 27,7");
});
