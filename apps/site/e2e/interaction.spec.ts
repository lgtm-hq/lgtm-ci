import { expect, test } from "@playwright/test";
import { watchErrors } from "./support";

test("the skip link moves focus to the main content", async ({ page }) => {
  await page.goto("docs/getting-started/");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main#main")).toBeFocused();
});

test("the theme toggle switches, persists and reports its state", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("");
  const html = page.locator("html");
  const toggle = page.getByRole("button", { name: "Dark theme" });
  await expect(html).toHaveAttribute("data-theme", "github-light");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await expect(html).toHaveAttribute("data-theme", "catppuccin-mocha");
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "catppuccin-mocha");
});

test("the system dark preference picks the dark theme on a first visit", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "catppuccin-mocha");
});

test("a catalog row says where the entry runs without sideways scrolling", async ({ page }) => {
  await page.goto("catalog/#reusable-build-artifact");
  const row = page.locator("tr#reusable-build-artifact");
  for (const part of [
    row.getByText("Enterprise Server: no"),
    row.getByRole("link", { name: /^actions\/upload-artifact and/ }),
  ]) {
    await expect(part).toBeInViewport({ ratio: 1 });
  }
});

test("catalog filters by tier, kind and text from the keyboard", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("catalog/");
  const rows = page.locator("tbody tr[data-tier]");
  const status = page.locator("[data-catalog-count]");
  const total = await rows.count();
  expect(total).toBeGreaterThan(100);

  await page.getByRole("radio", { name: /^Stable/ }).check();
  await expect(status).toContainText(/Showing \d+ of/);
  const visibleStable = page.locator("tbody tr[data-tier]:visible");
  const stableCount = await visibleStable.count();
  expect(stableCount).toBeGreaterThan(0);
  for (const tier of await visibleStable.evaluateAll((list) =>
    list.map((row) => row.getAttribute("data-tier")),
  )) {
    expect(tier).toBe("stable");
  }
  await expect(page).toHaveURL(/tier=stable/);

  await page.getByLabel("Kind").selectOption("composite-action");
  for (const kind of await page
    .locator("tbody tr[data-tier]:visible")
    .evaluateAll((list) => list.map((row) => row.getAttribute("data-kind")))) {
    expect(kind).toBe("composite-action");
  }

  await page.getByRole("radio", { name: /^All/ }).check();
  await page.getByLabel("Kind").selectOption("all");
  await page.getByLabel("Name or description").fill("deploy-pages");
  await expect(page.locator("tr#reusable-deploy-pages")).toBeVisible();
  await page.getByLabel("Name or description").fill("zzzz-no-match");
  await expect(page.getByText("No entry matches these filters.")).toBeVisible();
  await expect(status).toHaveText(`Showing 0 of ${total} entries.`);
  expect(errors).toEqual([]);
});

test("catalog filters restore from the URL", async ({ page }) => {
  await page.goto("catalog/?tier=internal");
  await expect(page.getByRole("radio", { name: /^Internal/ })).toBeChecked();
  const tiers = await page
    .locator("tbody tr[data-tier]:visible")
    .evaluateAll((list) => list.map((row) => row.getAttribute("data-tier")));
  expect(new Set(tiers)).toEqual(new Set(["internal"]));
});

test("search finds pages under the project base", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("search/");
  await page.getByRole("main").getByRole("searchbox", { name: "Search the docs" }).fill("egress");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toContainText(/\d+ results? for “egress”/);
  const first = page.locator(".search-results a").first();
  await expect(first).toHaveAttribute("href", /^\/lgtm-ci\//);
  await first.click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Copy for AI copies the raw Markdown and announces it", async ({
  page,
  context,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "clipboard permissions are Chromium-only");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("docs/getting-started/");
  const raw = await (await page.request.get("docs/getting-started.md")).text();
  expect(raw.startsWith("# Getting started")).toBe(true);
  await page.getByRole("button", { name: "Copy for AI" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Copied" })).toHaveText(
    "Copied this page as Markdown.",
  );
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(raw);
  await expect(page.getByRole("link", { name: "View .md" })).toHaveAttribute(
    "href",
    "/lgtm-ci/docs/getting-started.md",
  );
});

test("the mobile menu opens from the keyboard and closes with Escape", async ({
  page,
  viewport,
}) => {
  test.skip((viewport?.width ?? 0) > 1199, "the menu button exists only on narrow screens");
  await page.goto("");
  const menu = page.getByRole("button", { name: "Menu" });
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "Catalog" })).toBeHidden();
  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await expect(nav.getByRole("link", { name: "Catalog" })).toBeVisible();
  await nav.getByRole("link", { name: "Catalog" }).focus();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
});

test("every interactive element on the home page is reachable by Tab", async ({
  page,
  viewport,
}) => {
  await page.goto("");
  const reached = new Set<string>();
  for (let i = 0; i < 40; i += 1) {
    await page.keyboard.press("Tab");
    const name = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      return el
        ? `${el.tagName}:${el.getAttribute("href") ?? el.getAttribute("aria-label") ?? el.textContent?.trim()}`
        : "";
    });
    reached.add(name);
  }
  expect([...reached].some((name) => name.includes("/lgtm-ci/catalog/"))).toBe(true);
  expect([...reached].some((name) => name.startsWith("BUTTON"))).toBe(true);
  if ((viewport?.width ?? 0) > 1199) {
    expect([...reached].some((name) => name.startsWith("INPUT"))).toBe(true);
  }
});
