/**
 * The trading terminal end to end (M8, closing M8.6): a real market maker bot (`citrus bots mm`,
 * Anvil account 19) quotes lot 1, and the terminal shows it honestly: its levels in the book, its
 * label in the tape, its obligation as "only measured", what the bots see, and the weather risk as
 * an unvalidated rule model. Mehmet sells into the bot's bid with the shortcut; the portfolio follows.
 * Runs after `exchange`, on its chain.
 */
import { execFileSync } from "node:child_process";

import { type Page, expect, test } from "@playwright/test";

import { API_PORT, BACKEND_DIR, BACKEND_ENV, uvBin } from "./env";

const MEHMET = "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc";

test.describe.configure({ mode: "serial" });

let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
});

test.afterAll(async () => {
  await page.close();
});

async function api<T>(path: string): Promise<T> {
  const response = await page.request.get(`/api${path}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

/** The market maker is a local actor tool: it sends its orders to the E2E API (no keys). */
const bot = (...args: string[]) =>
  execFileSync(uvBin(), ["run", "citrus", "bots", ...args], {
    cwd: BACKEND_DIR,
    env: { ...process.env, ...BACKEND_ENV, CITRUS_BOT_API_URL: `http://127.0.0.1:${API_PORT}` },
    stdio: "pipe",
  }).toString();

type Book = { bids: { mm_grams: number; price_per_gram: string }[]; asks: { mm_grams: number }[] };

const form = () => page.getByTestId("order-form");

test("the market maker bot quotes lot 1 and the book marks its levels", async () => {
  bot("mm-setup", "--capital", "5000");
  // A round once the indexer has its capital and approvals (the API checks orders against them).
  await expect
    .poll(
      async () => {
        bot("mm");
        const book = await api<Book>("/exchange/books/1");
        return book.bids.filter((l) => l.mm_grams > 0).length;
      },
      { intervals: [1_000, 2_000, 3_000], timeout: 60_000 },
    )
    .toBeGreaterThan(0);

  await page.goto("/borsa?lot=1");
  const switcher = page.getByLabel("Hesap");
  await expect(switcher).toBeEnabled();
  await switcher.selectOption("dev-mehmet");
  await expect(page.locator("[data-feed=live]")).toBeVisible();
  // Its bids carry the PY badge; it holds nothing of the lot, so it has no asks.
  const bids = page.getByRole("table", { name: "Alışlar" });
  await expect(bids.locator("tr[data-mm]").first()).toContainText("PY");
  await expect(page.getByText("piyasa yapıcının emri (simülasyon botu)")).toBeVisible();
  // Its obligation is shown, and labelled as a measure nothing depends on.
  const duty = page.getByTestId("mm-duty");
  await expect(duty).toContainText("Piyasa yapıcı bugün");
  await expect(duty.locator("[data-honesty=measured]")).toHaveText("Yalnız ölçülür");
});

test("what the bots see: the Hal reference and the three presets, labelled", async () => {
  const signals = page.getByTestId("bot-signals");
  await expect(signals.locator("[data-strategy]")).toHaveCount(3);
  const card = page.locator("section", { has: page.getByRole("heading", { name: "Botlar ne görüyor" }) });
  await expect(card).toContainText(/Referans\s*27,5 SIM\/kg\s*Hal referansı/);
  await expect(card.locator("[data-honesty=simulation]")).toHaveText("Simülasyon içinde");
  await expect(card).toContainText("Varsayılan ön ayarlar");
  await expect(page.getByTestId("mm-view")).toContainText("Piyasa yapıcı merkezi 27,5 SIM/kg");
});

test("the risk strip is the unvalidated rule model, and on synthetic weather says it has nothing", async () => {
  const strip = page.getByTestId("risk-strip");
  await expect(strip.locator("[data-honesty=unvalidated]")).toHaveText("Doğrulanmamış kural modeli");
  await expect(strip).toContainText("Sentetik havada risk takvimi yok");
});

test("Mehmet sells 3 kg into the bot's bid with the shortcut; the tape names the bot", async () => {
  const best = (await api<Book>("/exchange/books/1")).bids[0];
  expect(best?.mm_grams).toBeGreaterThan(0);
  await form().getByRole("button", { name: "Hemen (kısayol)" }).click();
  await form().getByRole("button", { name: "Sat", exact: true }).click();
  await form().getByLabel("Miktar (kg)").fill("3");
  const approve = form().getByRole("button", { name: /onay(ı)? ver/ });
  if (await approve.isVisible()) {
    await approve.click();
    await expect(form().getByRole("button", { name: "Hemen sat" })).toBeEnabled();
  }
  await form().getByRole("button", { name: "Hemen sat" }).click();
  await expect(form().locator("[data-order-result]")).toHaveText(/^Eşleşti: 3 kg/);

  const first = page.getByTestId("trade-tape").locator("tbody tr").first();
  await expect(first).toContainText("Piyasa yapıcı");
  await expect(first.locator("[data-bot=market_maker]")).toHaveText("bot");
  await expect(first).toContainText("siz");
  await expect(page.getByText("bot: simülasyon botu; kararları simülasyon içinde.")).toBeVisible();

  // Settled and indexed: Mehmet holds 4 of his 7 kg.
  await expect
    .poll(async () => {
      const body = await api<{ positions: { lot_id: number; held: number }[] }>(
        `/accounts/${MEHMET}/positions`,
      );
      return body.positions.find((p) => p.lot_id === 1)?.held;
    })
    .toBe(4_000);
  await page.getByRole("tab", { name: "Portföyüm" }).click();
  await expect(page.getByTestId("positions").locator("[data-position-lot='1']")).toContainText("4 kg");
});

test("market quality counts the market maker, and nothing on the page is called AI", async () => {
  await expect(page.getByTestId("market-quality")).toContainText("Piyasa yapıcı varlığı · uyumu");
  await expect(page.getByTestId("market-quality").locator("[data-honesty=measured]")).toBeVisible();
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/\bAI\b|yapay zek/i);
});
