import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export const THEMES = ["github-light", "catppuccin-mocha"] as const;
export type Theme = (typeof THEMES)[number];

/** Representative pages: every template plus the longest reference page. */
export const PAGES = [
  { name: "home", path: "" },
  { name: "docs overview", path: "docs/" },
  { name: "getting started", path: "docs/getting-started/" },
  { name: "workflow contract", path: "docs/workflow-contract/" },
  { name: "migration", path: "docs/migration/v0.125/" },
  // GFM task lists: every checkbox needs its task text as name (WCAG 4.1.2).
  { name: "onboarding", path: "docs/onboarding/" },
  { name: "release changelog", path: "docs/release-changelog/" },
  { name: "catalog", path: "catalog/" },
  { name: "search", path: "search/?q=egress" },
] as const;

/** WCAG 2.0, 2.1 and 2.2 level A and AA rules. */
export const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Store the theme before any page script runs, as a returning visitor would have it. */
export async function useTheme(page: Page, theme: Theme): Promise<void> {
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("lgtm-ci-theme", value);
    } catch {
      // storage blocked; the test then asserts the attribute and fails visibly
    }
  }, theme);
}

/**
 * Record console errors, uncaught exceptions and failed or 4xx/5xx
 * same-origin requests for the rest of the test.
 */
export function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  page.on("requestfailed", (request) => errors.push(`requestfailed: ${request.url()}`));
  page.on("response", (response) => {
    if (response.status() >= 400) errors.push(`HTTP ${response.status()}: ${response.url()}`);
  });
  return errors;
}

/** axe violations as readable lines. */
export async function axeViolations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
  return results.violations.map(
    (violation) =>
      `${violation.id} (${violation.impact}): ${violation.help} — ${violation.nodes
        .slice(0, 3)
        .map((node) => node.target.join(" "))
        .join(" | ")}`,
  );
}

/** The page must not scroll sideways. */
export async function expectNoHorizontalScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => {
    const root = document.documentElement;
    return root.scrollWidth - root.clientWidth;
  });
  expect(overflow, "document is wider than the viewport").toBeLessThanOrEqual(0);
}
