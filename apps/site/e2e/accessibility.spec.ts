import { expect, test } from "@playwright/test";
import {
  PAGES,
  THEMES,
  axeViolations,
  expectNoHorizontalScroll,
  useTheme,
  watchErrors,
} from "./support";

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    for (const { name, path } of PAGES) {
      test(`${name}: no WCAG A/AA violations, overflow or errors`, async ({ page }) => {
        await useTheme(page, theme);
        const errors = watchErrors(page);
        await page.goto(path, { waitUntil: "networkidle" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        if (name === "search") await expect(page.getByRole("status")).toContainText(/result/);
        expect(await axeViolations(page)).toEqual([]);
        await expectNoHorizontalScroll(page);
        expect(errors).toEqual([]);
      });
    }
  });
}

test("the 404 page is accessible and answers 404", async ({ page }) => {
  const response = await page.goto("no-such-page/");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Page not found");
  expect(await axeViolations(page)).toEqual([]);
  await expectNoHorizontalScroll(page);
});

test.describe("forced colors", () => {
  test.use({ forcedColors: "active" });

  for (const path of ["", "catalog/", "docs/getting-started/"]) {
    test(`${path || "home"}: controls stay visible and focus stays outlined`, async ({ page }) => {
      await page.goto(path);
      expect(await axeViolations(page)).toEqual([]);
      await page.keyboard.press("Tab");
      const skip = page.getByRole("link", { name: "Skip to content" });
      await expect(skip).toBeFocused();
      await expect(skip).toBeInViewport();
      const toggle = page.getByRole("button", { name: "Dark theme" });
      await toggle.focus();
      const outline = await toggle.evaluate((element) => getComputedStyle(element).outlineStyle);
      expect(outline).not.toBe("none");
      const border = await toggle.evaluate((element) => getComputedStyle(element).borderTopStyle);
      expect(border).toBe("solid");
    });
  }
});

test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });

  test("turns off smooth scrolling and transitions", async ({ page }) => {
    await page.goto("");
    const motion = await page.evaluate(() => {
      const card = document.querySelector(".card");
      return {
        scroll: getComputedStyle(document.documentElement).scrollBehavior,
        transition: card ? Number.parseFloat(getComputedStyle(card).transitionDuration) : 0,
      };
    });
    expect(motion.scroll).toBe("auto");
    expect(motion.transition).toBeLessThan(0.01);
  });
});
