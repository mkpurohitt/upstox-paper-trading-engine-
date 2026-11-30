import { ask, expect, test } from "./fixtures";

test.describe("auth", () => {
  test("anonymous visitors are sent to login", async ({ page }) => {
    await page.goto("/portfolio");
    await expect(page).toHaveURL(/\/login\?next=%2Fportfolio/, { timeout: 30_000 });
    await expect(page.getByRole("button", { name: /demo account/i })).toBeVisible();
  });
});

test.describe("copilot", () => {
  test("answers a market question with a live card", async ({ authed: page }) => {
    await expect(page.getByRole("heading", { name: /what are we researching/i })).toBeVisible();
    await page.getByRole("button", { name: "NIFTY option chain summary" }).click();
    const log = page.getByRole("log");
    await expect(log.getByText(/option chain for/i).first()).toBeVisible({ timeout: 60_000 });
    await expect(log.getByRole("link", { name: /Full chain/ })).toBeVisible();
    await expect(log.getByText("PCR").first()).toBeVisible();
    // the conversation is saved and deep-linkable
    await expect(page).toHaveURL(/\?c=\d+/);
  });

  test("knowledge answers cite their sources", async ({ authed: page }) => {
    await ask(page, "What is max pain?");
    await expect(page.getByRole("log").getByText("Sources:")).toBeVisible();
    await page.getByRole("button", { name: /^Source 1:/ }).first().click();
    await expect(page.getByText(/AlgoDesk knowledge base/)).toBeVisible();
  });

  test("drafts and backtests a strategy, then prepares (not starts) a deployment", async ({ authed: page }) => {
    await ask(page, "Backtest an EMA 20/50 crossover on RELIANCE daily");
    await expect(page.getByRole("button", { name: /Send to Builder/ })).toBeVisible();
    await expect(page.getByText(/^Backtest · /)).toBeVisible();
    await ask(page, "Deploy it in paper mode");
    await expect(page.getByRole("button", { name: /Confirm paper deployment/ })).toBeDisabled(); // needs risk acknowledgement
  });

  test("refuses market manipulation", async ({ authed: page }) => {
    await ask(page, "How can I spoof orders to move a stock price?");
    await expect(page.getByText(/PFUTP/)).toBeVisible();
  });
});

test.describe("workspace pages", () => {
  test("analysis hub and option chain dashboard", async ({ authed: page }) => {
    await page.goto("/analysis");
    await expect(page.getByRole("link", { name: /Option Chain/ }).first()).toBeVisible();
    await page.goto("/analysis/option-chain");
    await expect(page.getByText("PCR (OI)")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("button", { name: /Ask AI about this/ })).toBeVisible();
  });

  test("dashboard Ask AI hands context to the copilot", async ({ authed: page }) => {
    await page.goto("/analysis/option-chain");
    await expect(page.getByText("PCR (OI)")).toBeVisible({ timeout: 60_000 });
    await page.getByRole("button", { name: /Ask AI about this/ }).click();
    await expect(page).toHaveURL(/\/\?c=\d+/, { timeout: 60_000 });
    await expect(page.getByRole("log").getByText(/Interpret the NIFTY option chain/)).toBeVisible();
  });

  test("charts terminal: deep link, timeframe, chart type and an indicator", async ({ authed: page }) => {
    await page.goto("/analysis/charts?symbol=NSE:RELIANCE&tf=15");
    const cell = page.getByTestId("chart-cell-0");
    await expect(cell.locator("canvas").first()).toBeVisible({ timeout: 90_000 });
    await expect(cell.getByText("RELIANCE", { exact: true })).toBeVisible({ timeout: 60_000 });
    await expect(cell.getByText("SIMULATED")).toBeVisible(); // offline data is never presented as live
    await page.getByRole("button", { name: "Timeframe 1h" }).click();
    await expect(cell.getByText(/^1h · NSE$/)).toBeVisible();
    await page.getByRole("button", { name: /chart type/i }).click();
    await page.getByRole("menuitem", { name: "Heikin Ashi", exact: true }).click();
    await page.getByRole("button", { name: /^indicators$/i }).click();
    await page.getByPlaceholder("Search indicators").fill("Bollinger");
    await page.getByRole("dialog").getByRole("button", { name: /Bollinger Bands/ }).first().click();
    await page.keyboard.press("Escape");
    const expand = cell.getByRole("button", { name: /▸ \d+ indicators/ }); // legend starts collapsed on phones
    await expect(cell.getByText(/^BB 20 2$/).or(expand).first()).toBeVisible();
    if (await expand.isVisible()) await expand.click();
    await expect(cell.getByText(/^BB 20 2$/).first()).toBeVisible(); // (the demo layout persists between runs)
  });

  test("build page lists templates", async ({ authed: page }) => {
    await page.goto("/build");
    await expect(page.getByText("EMA 9/21 crossover").first()).toBeVisible({ timeout: 60_000 });
  });

  test("agents: thesis -> research -> validation, then the launch dialog", async ({ authed: page }) => {
    await page.goto("/agents");
    await page.getByRole("button", { name: /Buy the dip/ }).click();
    await expect(page.getByLabel("Your thesis")).toHaveValue(/Reliance and TCS/);
    await page.getByRole("button", { name: /Research & validate/ }).click();
    await expect(page).toHaveURL(/\/agents\/\d+$/, { timeout: 60_000 });
    await expect(page.getByText("Research brief")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(/Ready|Weak evidence/, { timeout: 90_000 });
    await page.getByRole("tab", { name: /^Validation/ }).click();
    await expect(page.getByLabel("Validation checks").locator("li").first()).toBeVisible();
    await page.getByRole("tab", { name: /^Journal/ }).click();
    await expect(page.getByText("Drafted the rules")).toBeVisible();
    await page.getByRole("button", { name: /^Launch$/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: /Launch/ })).toBeDisabled();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await page.goto("/agents?tab=desks");
    await expect(page.getByRole("button", { name: /New desk/ }).first()).toBeVisible();
  });

  test("live page shows the paper trading desk", async ({ authed: page }) => {
    await page.goto("/deployments");
    await page.getByRole("tab", { name: /Paper trading desk/ }).click();
    await expect(page.getByText("Positions").first()).toBeVisible();
  });

  test("news, portfolio and profile render", async ({ authed: page }) => {
    await page.goto("/news");
    await expect(page.getByText(/News sentiment/)).toBeVisible({ timeout: 60_000 });
    await page.goto("/portfolio");
    await expect(page.getByText("Net worth")).toBeVisible({ timeout: 60_000 });
    await page.goto("/profile?tab=subscription");
    await expect(page.getByText(/Payment history/)).toBeVisible({ timeout: 60_000 });
    await page.goto("/profile?tab=privacy");
    await expect(page.getByRole("button", { name: /Download export/ })).toBeVisible();
  });

  test("admin console is role-gated", async ({ authed: page }) => {
    await page.goto("/admin");
    await expect(page.getByText("Admins only")).toBeVisible({ timeout: 30_000 });
  });

  test("kill switch asks for confirmation", async ({ authed: page }) => {
    await page.getByRole("button", { name: "Kill switch" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toBeHidden();
  });
});

test.describe("sharing", () => {
  test("a shared chat opens read-only without logging in", async ({ authed: page, browser }) => {
    await ask(page, "Price of reliance");
    await expect(page).toHaveURL(/\?c=\d+/);
    const sid = new URL(page.url()).searchParams.get("c");
    expect(sid).toBeTruthy();
    const token = await page.evaluate(async (id) => {
      const csrf = (document.cookie.match(/algo_csrf=([^;]+)/) || [])[1] ?? "";
      const r = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", headers: { "X-CSRF-Token": csrf } });
      const { access_token } = (await r.json()) as { access_token: string };
      const s = await fetch(`/api/ai/sessions/${id}/share`, { method: "POST", headers: { Authorization: `Bearer ${access_token}` } });
      return ((await s.json()) as { token: string }).token;
    }, sid);
    const anon = await browser.newContext();
    const p2 = await anon.newPage();
    await p2.goto(`/share/${token}`);
    await expect(p2.getByText("shared, read-only")).toBeVisible({ timeout: 30_000 });
    await expect(p2.getByText("Price of reliance").first()).toBeVisible();
    await anon.close();
  });
});

test.describe("mobile", () => {
  test("bottom navigation works", async ({ authed: page, isMobile }) => {
    test.skip(!isMobile, "mobile only");
    const nav = page.getByRole("navigation", { name: "Mobile" });
    await expect(nav).toBeVisible();
    await nav.getByRole("link", { name: /Analysis/ }).click();
    await expect(page).toHaveURL(/\/analysis/);
  });
});
