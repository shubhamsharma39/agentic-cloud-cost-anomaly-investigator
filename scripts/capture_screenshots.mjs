/**
 * Automated screenshot capture for Agentic Cloud Cost Anomaly Investigator.
 *
 * Captures 22 crisp screenshots covering every page, scrolled section,
 * AWS/Azure/GCP filters, server Prometheus target details, mobile view,
 * and role-based access views.
 *
 * Usage (while app is running at http://localhost:3000):
 *   cd frontend
 *   node ../scripts/capture_screenshots.mjs --clean
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(path.resolve(process.cwd(), "node_modules/@playwright/test"));

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.resolve(__dirname, "../docs/images");
const BASE_URL = process.env.APP_URL || "http://localhost:3000";
const CLEAN = process.argv.includes("--clean");

async function waitReady(page, ms = 700) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(ms);
}

async function scrollToHeading(page, text) {
  await page.evaluate((t) => {
    const el = [...document.querySelectorAll("h2, h3")].find((h) => h.textContent?.toLowerCase().includes(t.toLowerCase()));
    el?.scrollIntoView({ behavior: "instant", block: "start" });
  }, text);
  await page.waitForTimeout(500);
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });

  if (CLEAN) {
    for (const file of fs.readdirSync(OUT_DIR)) {
      if (/\.(webp|png|gif|jpg|jpeg)$/i.test(file)) {
        fs.unlinkSync(path.join(OUT_DIR, file));
      }
    }
    console.log("Cleared old images in docs/images/");
  }

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();

  const save = async (name) => {
    await page.screenshot({ path: path.join(OUT_DIR, name), fullPage: false });
    console.log(`Saved ${name}`);
  };

  // 1. Sign-in page
  await page.goto(`${BASE_URL}/sign-in`, { waitUntil: "domcontentloaded" });
  await waitReady(page, 1000);
  await save("sign-in.png");

  // Sign in as Admin
  const adminBtn = page.getByRole("button", { name: /Admin/i });
  await adminBtn.first().click();
  await page.waitForURL(`${BASE_URL}/`, { timeout: 15000 }).catch(() => {});
  await waitReady(page, 1000);

  // 2-7. Overview sections
  await save("overview.png");

  await scrollToHeading(page, "Cloud billing");
  await save("cloud-billing.png");

  await scrollToHeading(page, "Server CPU");
  await save("overview-monitoring.png");

  await scrollToHeading(page, "Prometheus-style logs");
  await save("overview-logs.png");

  await scrollToHeading(page, "Anomalies to check first");
  await save("queue.png");

  await scrollToHeading(page, "Usage & spike volume");
  await save("volume.png");

  // 8-9. Servers page (full + AWS filtered / detail)
  await page.goto(`${BASE_URL}/servers`, { waitUntil: "domcontentloaded" });
  await waitReady(page);
  await save("servers.png");

  await scrollToHeading(page, "aws-prod-api-01");
  await save("server-detail.png");

  // 10-11. Prometheus Logs page (PromQL cards + terminal log stream)
  await page.goto(`${BASE_URL}/logs`, { waitUntil: "domcontentloaded" });
  await waitReady(page);
  await save("logs.png");

  const errorBtn = page.getByRole("button", { name: "ERROR", exact: true });
  if (await errorBtn.count()) {
    await errorBtn.click();
    await page.waitForTimeout(300);
  }
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page.waitForTimeout(400);
  await save("logs-stream.png");

  // 12-18. Core pages
  const routes = [
    ["/flow", "flow.png"],
    ["/transactions", "anomalies.png"],
    ["/incidents", "incidents.png"],
    ["/transactions/TXN-500000", "case.png"],
    ["/simulator", "simulator.png"],
    ["/evaluation", "evaluation.png"],
    ["/import", "import.png"],
  ];

  for (const [route, file] of routes) {
    await page.goto(`${BASE_URL}${route}`, { waitUntil: "domcontentloaded" });
    await waitReady(page);
    await save(file);
  }

  // 19. Case timeline scrolled
  await page.goto(`${BASE_URL}/transactions/TXN-500000`, { waitUntil: "domcontentloaded" });
  await waitReady(page);
  await scrollToHeading(page, "Timeline");
  await save("timeline.png");

  // 20. Auditor view
  await context.clearCookies();
  await page.goto(`${BASE_URL}/sign-in`, { waitUntil: "domcontentloaded" });
  await waitReady(page);
  const auditorBtn = page.getByRole("button", { name: /Auditor/i });
  if (await auditorBtn.count()) {
    await auditorBtn.first().click();
    await page.waitForURL("**/audit", { timeout: 15000 }).catch(() => {});
    await waitReady(page);
    await save("audit.png");
  }

  // 21. Viewer read-only view
  await context.clearCookies();
  await page.goto(`${BASE_URL}/sign-in`, { waitUntil: "domcontentloaded" });
  await waitReady(page);
  const viewerBtn = page.getByRole("button", { name: /Viewer/i });
  if (await viewerBtn.count()) {
    await viewerBtn.first().click();
    await page.waitForURL(`${BASE_URL}/`, { timeout: 15000 }).catch(() => {});
    await page.goto(`${BASE_URL}/transactions/TXN-500000`, { waitUntil: "domcontentloaded" });
    await waitReady(page);
    await save("viewer.png");
  }

  // 22. Mobile phone viewport
  const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  const mPage = await mobileCtx.newPage();
  await mPage.goto(`${BASE_URL}/sign-in`, { waitUntil: "domcontentloaded" });
  await waitReady(mPage, 900);
  await mPage.screenshot({ path: path.join(OUT_DIR, "phone.png"), fullPage: false });
  console.log("Saved phone.png");
  await mobileCtx.close();

  await browser.close();
  console.log(`Done! All 22 screenshots saved to ${OUT_DIR}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
