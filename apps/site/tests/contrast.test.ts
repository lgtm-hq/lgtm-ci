import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contrastRatio, luminance, parseHex } from "../scripts/contrast.mjs";
import {
  CONTRAST_PAIRS,
  MIN_CONTRAST,
  MIN_NON_TEXT_CONTRAST,
  NON_TEXT_PAIRS,
  THEMES,
  buildThemeCss,
  contrastFailures,
  loadThemes,
  stripRemoteFonts,
} from "../scripts/themes.mjs";

describe("contrast math", () => {
  it("matches the WCAG reference values", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrastRatio("#ffffff", "#ffffff")).toBeCloseTo(1, 5);
    expect(contrastRatio("#767676", "#ffffff")).toBeCloseTo(4.54, 2);
    expect(luminance("#fff")).toBeCloseTo(1, 5);
  });

  it("rejects colours it cannot judge", () => {
    expect(() => parseHex("rgba(0,0,0,0.5)")).toThrow(/opaque hex/);
    expect(() => parseHex("#12345")).toThrow(/opaque hex/);
  });
});

describe("site themes", () => {
  const themes = loadThemes();

  it("offers exactly github-light and catppuccin-mocha", () => {
    expect(Object.keys(themes).sort()).toEqual([THEMES.dark, THEMES.light].sort());
  });

  it("requires at least 4.6:1 for text", () => {
    expect(MIN_CONTRAST).toBeGreaterThanOrEqual(4.6);
  });

  for (const [id, { site }] of Object.entries(themes)) {
    describe(id, () => {
      for (const [fg, bg] of CONTRAST_PAIRS) {
        it(`${fg} on ${bg} reaches ${MIN_CONTRAST}:1`, () => {
          expect(contrastRatio(site[fg], site[bg])).toBeGreaterThanOrEqual(MIN_CONTRAST);
        });
      }
      for (const [fg, bg] of NON_TEXT_PAIRS) {
        it(`${fg} on ${bg} reaches ${MIN_NON_TEXT_CONTRAST}:1`, () => {
          expect(contrastRatio(site[fg], site[bg])).toBeGreaterThanOrEqual(MIN_NON_TEXT_CONTRAST);
        });
      }
    });
  }

  it("reports no failures overall", () => {
    expect(contrastFailures(themes)).toEqual([]);
  });

  it("flags a pair that falls short", () => {
    const broken = structuredClone(themes);
    const light = broken[THEMES.light];
    if (!light) throw new Error("light theme missing");
    light.site["--site-fg-muted"] = "#aaaaaa";
    expect(contrastFailures(broken).join("\n")).toMatch(/--site-fg-muted #aaaaaa on --site-bg/);
  });
});

describe("generated theme stylesheet", () => {
  const css = buildThemeCss();

  it("loads no fonts or styles from other hosts", () => {
    expect(css).not.toMatch(/@import/);
    expect(css).not.toMatch(/url\(\s*["']?(https?:)?\/\//);
  });

  it("declares every site token for both themes", () => {
    for (const id of Object.values(THEMES)) {
      expect(css).toContain(`[data-theme="${id}"]`);
    }
    for (const [fg, bg] of [...CONTRAST_PAIRS, ...NON_TEXT_PAIRS]) {
      expect(css.split(`${fg}:`).length - 1).toBe(2);
      expect(css.split(`${bg}:`).length - 1).toBe(2);
    }
  });

  it("strips remote @import and @font-face rules", () => {
    const input = [
      "@import url('https://fonts.example.com/a.css');",
      "@font-face { font-family: X; src: url(https://fonts.example.com/x.woff2); }",
      '[data-theme="x"] { --turbo-bg-base: #fff; }',
    ].join("\n");
    expect(stripRemoteFonts(input).trim()).toBe('[data-theme="x"] { --turbo-bg-base: #fff; }');
  });

  it("is the stylesheet the site imports", () => {
    const generated = readFileSync(
      new URL("../src/styles/themes.generated.css", import.meta.url),
      "utf8",
    );
    expect(generated).toBe(css);
  });
});
