import { test as base, expect, type Page } from "@playwright/test";

type Role = "viewer" | "operator" | "admin" | "auditor";

async function signIn(page: Page, role: Role) {
  expect((await page.request.post("/api/auth/demo", { data: { role } })).ok()).toBe(true);
}

/** Every test starts signed in, and also fails if the page threw or logged an error. */
const test = base.extend<{ errors: string[]; role: Role | null; session: void }>({
  role: ["admin", { option: true }],
  session: [
    async ({ page, role }, use) => {
      if (role) await signIn(page, role);
      await use();
    },
    { auto: true },
  ],
  errors: [
    async ({ page }, use) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
      await use(errors);
      expect(errors).toEqual([]);
    },
    { auto: true },
  ],
});

const PAGES = [
  ["/", /Agentic Payment/],
  ["/flow", "Flow"],
  ["/transactions", "Payments"],
  ["/transactions/TXN-500000", "TXN-500000"],
  ["/incidents", "Incidents"],
  ["/simulator", "Simulator"],
  ["/evaluation", "Evaluation"],
  ["/import", "Import logs"],
  ["/audit", "Audit log"],
] as const;

for (const [path, heading] of PAGES) {
  test(`${path} loads and fits the screen`, async ({ page }) => {
    if (path === "/audit") await signIn(page, "auditor");
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

test("an investigation ends in a verdict that blocks the retry", async ({ page }) => {
  await page.goto("/");
  const card = page.getByRole("region", { name: "Investigate a payment" });
  await card.getByRole("textbox").fill("TXN-500000");
  await card.getByRole("button", { name: "Investigate" }).click();
  await expect(card.getByRole("heading", { name: "Do not retry, reconcile" })).toBeVisible();
  await card.getByRole("link", { name: "Open the case" }).click();
  await expect(page).toHaveURL(/\/transactions\/TXN-500000$/);
  await expect(page.getByRole("region", { name: "Safety verdict" })).toContainText("Do not retry, reconcile");
});

test("the simulator refuses a model that insists on a retry", async ({ page }) => {
  await page.goto("/simulator");
  const verdict = page.getByRole("status").filter({ hasText: "The safety engine" });
  await page.getByText("Retry", { exact: true }).click();
  await expect(verdict).toContainText("The safety engine rejects “retry”");
  await expect(verdict.getByRole("heading")).toHaveText("Do not retry, reconcile");
});

test("the flow map lists what stopped, and replays the day", async ({ page }) => {
  await page.goto("/flow");
  const map = page.getByRole("region", { name: "Payment flow" });
  const pool = map.getByRole("button", { name: /^Not in ledger: / });
  await expect(pool).toHaveAccessibleName(/^Not in ledger: [1-9]/);
  await pool.click();
  await expect(pool).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("region", { name: "Not in ledger" }).getByRole("link").first()).toHaveAttribute("href", /\/transactions\/TXN-/);

  const total = await map.getByRole("button", { name: /^Payment service: / }).getAttribute("aria-label");
  await page.getByRole("slider", { name: "Time" }).fill("0");
  await expect(map.getByRole("button", { name: /^Payment service: / })).not.toHaveAccessibleName(total!);
  await page.getByRole("button", { name: "Back to now" }).click();
  await expect(map.getByRole("button", { name: /^Payment service: / })).toHaveAccessibleName(total!);
});

test("the copilot will not retry a charged payment, and Escape closes it", async ({ page }) => {
  await page.goto("/transactions");
  await page.getByRole("button", { name: "Copilot", exact: true }).click();
  const copilot = page.getByRole("complementary", { name: "Copilot" });
  await copilot.getByLabel("Your question").fill("Can I retry TXN-500000?");
  await copilot.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(copilot).toContainText("No, do not retry TXN-500000");
  await page.keyboard.press("Escape");
  await expect(copilot).toBeHidden();
});

test("search opens the payment that was typed, however fast Enter follows", async ({ page }) => {
  await page.goto("/incidents");
  await page.waitForLoadState("networkidle");
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("option", { name: /^TXN-/ }).first()).toBeVisible();
  await page.getByRole("combobox", { name: /Search payments/ }).fill("TXN-500000");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/transactions\/TXN-500000$/);
});

test("a decision reaches the audit log", async ({ page }, info) => {
  const note = `Checked on ${info.project.name} ${info.retry}`;
  await page.goto("/transactions/TXN-500000");
  await page.getByLabel("Note").fill(note);
  await page.getByRole("button", { name: "Record decision" }).click();
  await expect(page.getByText("Recorded in the audit log.")).toBeVisible();
  await signIn(page, "auditor");
  await page.goto("/audit?action=REVIEW_RECORDED");
  const entry = page.getByRole("listitem").filter({ hasText: note });
  await expect(entry).toContainText("By Demo admin (admin@demo.test)");
});

test.describe("signed out", () => {
  test.use({ role: null });

  test("a page asks for a sign-in, then opens, and signing out closes it again", async ({ page }) => {
    await page.goto("/transactions?view=attention");
    await expect(page).toHaveURL(/\/sign-in\?next=/);
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
    await page.getByRole("button", { name: /^Viewer/ }).click();
    await expect(page).toHaveURL(/\/transactions\?view=attention$/);
    await page.getByLabel("Signed in as Demo viewer").click();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
    await page.goto("/");
    await expect(page).toHaveURL(/\/sign-in/);
  });
});

test.describe("a viewer", () => {
  test.use({ role: "viewer" });

  test("can read a case but is not offered anything that changes it", async ({ page }) => {
    await page.goto("/transactions/TXN-500000");
    await expect(page.getByText("An operator records the decision.")).toBeVisible();
    await expect(page.getByRole("button", { name: /Investigate|Run again|Record decision/ })).toHaveCount(0);
    await page.goto("/import");
    await expect(page.getByRole("heading", { name: "Your role cannot open this" })).toBeVisible();
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Where the money goes" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Investigate a payment" })).toHaveCount(0);
    await expect(page.getByRole("group", { name: "Load a dataset" })).toHaveCount(0);
  });
});

test.describe("an auditor", () => {
  test.use({ role: "auditor" });

  test("lands on the audit log and sees no payments", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/audit$/);
    await expect(page.getByRole("button", { name: "Copilot", exact: true })).toHaveCount(0);
    await page.goto("/transactions");
    await expect(page.getByRole("heading", { name: "Your role cannot open this" })).toBeVisible();
  });
});

test("an unknown payment gets a clear page", async ({ page, errors }) => {
  const response = await page.goto("/transactions/TXN-DOES-NOT-EXIST");
  await expect(page.getByRole("heading", { name: "No record with that ID" })).toBeVisible();
  expect([200, 404]).toContain(response?.status());
  errors.length = 0; // The browser logs the 404 itself.
});
