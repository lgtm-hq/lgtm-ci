#!/usr/bin/env node
/**
 * Build the site's theme stylesheet from @lgtm-hq/turbo-themes.
 *
 * The site ships two turbo themes: github-light and catppuccin-mocha. Their
 * published CSS @imports vendor web fonts from third-party hosts; those lines
 * are dropped because the site self-hosts Sora and JetBrains Mono. On top of
 * the turbo tokens each theme gets the site's semantic tokens (--site-*),
 * which the layout and components use. Every text pair the site paints is
 * listed in CONTRAST_PAIRS and must reach MIN_CONTRAST in both themes
 * (tests/contrast.test.ts); a theme token that falls short is replaced here,
 * never in a component.
 *
 * Run directly (bun run themes) to write src/styles/themes.generated.css.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { contrastRatio } from "./contrast.mjs";

/** The two themes the site offers, keyed by appearance. */
export const THEMES = Object.freeze({ light: "github-light", dark: "catppuccin-mocha" });

/** Minimum contrast for every text pair: WCAG AA (4.5:1) plus a margin. */
export const MIN_CONTRAST = 4.6;

/** Minimum contrast for control borders and the focus ring (WCAG 1.4.11). */
export const MIN_NON_TEXT_CONTRAST = 3;

const require = createRequire(import.meta.url);

/** Read one published turbo theme stylesheet. */
export function readTurboThemeCss(themeId) {
  const path = require.resolve(`@lgtm-hq/turbo-themes/css/themes/${themeId}.css`);
  return readFileSync(path, "utf8");
}

/** Drop @import and @font-face rules that load from other hosts. */
export function stripRemoteFonts(css) {
  return css
    .replace(/@import\s+url\(\s*["']?(?:https?:)?\/\/[^)]*\)\s*;?\s*/gi, "")
    .replace(/@font-face\s*\{[^}]*url\(\s*["']?(?:https?:)?\/\/[^}]*\}\s*/gi, "");
}

/** Map each `--turbo-*` custom property declared for the theme to its value. */
export function parseTokens(css, themeId) {
  const block = new RegExp(`\\[data-theme="${themeId}"\\]\\s*\\{([^}]*)\\}`).exec(css);
  if (!block) throw new Error(`no [data-theme="${themeId}"] block in turbo-themes CSS`);
  const tokens = {};
  for (const [, name, value] of block[1].matchAll(/(--turbo-[\w-]+)\s*:\s*([^;]+);/g)) {
    tokens[name] = value.trim();
  }
  return tokens;
}

/**
 * The site's semantic tokens for one theme, derived from its turbo tokens.
 * Each replaced turbo value says why.
 * @param {string} themeId
 * @param {Record<string, string>} t
 * @returns {Record<string, string>}
 */
export function siteTokens(themeId, t) {
  const dark = themeId === THEMES.dark;
  return {
    "--site-bg": t["--turbo-bg-base"],
    "--site-bg-raised": t["--turbo-bg-surface"],
    "--site-bg-code": t["--turbo-code-block-bg"],
    "--site-fg": t["--turbo-text-primary"],
    "--site-fg-muted": t["--turbo-text-secondary"],
    "--site-border": t["--turbo-border-default"],
    // github-light's border (#d1d9e0) is a hairline; form controls need 3:1.
    "--site-border-strong": dark ? t["--turbo-border-default"] : "#818b98",
    "--site-link": t["--turbo-link-default"],
    "--site-accent": t["--turbo-brand-primary"],
    "--site-accent-fg": dark ? t["--turbo-brand-primary-text"] : "#ffffff",
    "--site-code-fg": t["--turbo-code-block-fg"],
    "--site-focus": t["--turbo-brand-primary"],
    "--site-selection-bg": t["--turbo-selection-bg"],
    "--site-selection-fg": t["--turbo-selection-fg"],
    "--site-tier-stable": t["--turbo-state-success"],
    "--site-tier-preview": t["--turbo-state-info"],
    // github-light's danger (#d1242f) is under 4.6:1 on the raised surface.
    "--site-tier-deprecated": dark ? t["--turbo-state-danger"] : "#a40e26",
    "--site-tier-internal": t["--turbo-text-secondary"],
    "--site-note": t["--turbo-state-info"],
    // github-light's warning (#9a6700) is under 4.6:1 on the raised surface.
    "--site-warn": dark ? t["--turbo-state-warning"] : "#7d4e00",
    "--site-danger": dark ? t["--turbo-state-danger"] : "#a40e26",
    "--site-syntax-comment": t["--turbo-syntax-comment"],
    "--site-syntax-keyword": t["--turbo-syntax-keyword"],
    "--site-syntax-string": t["--turbo-syntax-string"],
    "--site-syntax-number": dark ? t["--turbo-syntax-number"] : "#7d4e00",
    "--site-syntax-function": t["--turbo-syntax-function"],
    "--site-syntax-tag": dark ? t["--turbo-syntax-tag"] : "#a40e26",
    "--site-syntax-punctuation": t["--turbo-syntax-punctuation"],
  };
}

/**
 * Foreground and background token pairs the site paints text with.
 * @type {ReadonlyArray<readonly [string, string]>}
 */
export const CONTRAST_PAIRS = Object.freeze([
  ["--site-fg", "--site-bg"],
  ["--site-fg", "--site-bg-raised"],
  ["--site-fg-muted", "--site-bg"],
  ["--site-fg-muted", "--site-bg-raised"],
  ["--site-link", "--site-bg"],
  ["--site-link", "--site-bg-raised"],
  ["--site-accent-fg", "--site-accent"],
  ["--site-code-fg", "--site-bg-code"],
  ["--site-link", "--site-bg-code"],
  ["--site-selection-fg", "--site-selection-bg"],
  ["--site-tier-stable", "--site-bg"],
  ["--site-tier-stable", "--site-bg-raised"],
  ["--site-tier-preview", "--site-bg"],
  ["--site-tier-preview", "--site-bg-raised"],
  ["--site-tier-internal", "--site-bg"],
  ["--site-tier-internal", "--site-bg-raised"],
  ["--site-tier-deprecated", "--site-bg"],
  ["--site-tier-deprecated", "--site-bg-raised"],
  ["--site-note", "--site-bg-raised"],
  ["--site-warn", "--site-bg-raised"],
  ["--site-danger", "--site-bg-raised"],
  ["--site-syntax-comment", "--site-bg-code"],
  ["--site-syntax-keyword", "--site-bg-code"],
  ["--site-syntax-string", "--site-bg-code"],
  ["--site-syntax-number", "--site-bg-code"],
  ["--site-syntax-function", "--site-bg-code"],
  ["--site-syntax-tag", "--site-bg-code"],
  ["--site-syntax-punctuation", "--site-bg-code"],
]);

/**
 * Non-text pairs (control borders, focus ring) that need 3:1 (WCAG 1.4.11).
 * @type {ReadonlyArray<readonly [string, string]>}
 */
export const NON_TEXT_PAIRS = Object.freeze([
  ["--site-border-strong", "--site-bg"],
  ["--site-border-strong", "--site-bg-raised"],
  ["--site-focus", "--site-bg"],
  ["--site-focus", "--site-bg-raised"],
]);

/**
 * Tokens of both themes: { [themeId]: { turbo, site } }.
 * @returns {Record<string, { turbo: Record<string, string>, site: Record<string, string> }>}
 */
export function loadThemes() {
  return Object.fromEntries(
    Object.values(THEMES).map((id) => {
      const turbo = parseTokens(stripRemoteFonts(readTurboThemeCss(id)), id);
      return [id, { turbo, site: siteTokens(id, turbo) }];
    }),
  );
}

/** Every pair below its minimum, as readable strings; empty means all pass. */
export function contrastFailures(themes = loadThemes()) {
  const failures = [];
  for (const [id, { site }] of Object.entries(themes)) {
    const check = (pairs, minimum) => {
      for (const [fg, bg] of pairs) {
        const ratio = contrastRatio(site[fg], site[bg]);
        if (ratio < minimum) {
          failures.push(`${id}: ${fg} ${site[fg]} on ${bg} ${site[bg]} is ${ratio.toFixed(2)}:1`);
        }
      }
    };
    check(CONTRAST_PAIRS, MIN_CONTRAST);
    check(NON_TEXT_PAIRS, MIN_NON_TEXT_CONTRAST);
  }
  return failures;
}

/** The generated stylesheet: sanitized turbo themes plus the site tokens. */
export function buildThemeCss() {
  const parts = ["/* Generated by scripts/themes.mjs from @lgtm-hq/turbo-themes. Do not edit. */"];
  for (const id of Object.values(THEMES)) {
    const css = stripRemoteFonts(readTurboThemeCss(id)).trim();
    const site = siteTokens(id, parseTokens(css, id));
    const declarations = Object.entries(site)
      .map(([name, value]) => `  ${name}: ${value};`)
      .join("\n");
    parts.push(css, `[data-theme="${id}"] {\n${declarations}\n}`);
  }
  return `${parts.join("\n\n")}\n`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const failures = contrastFailures();
  if (failures.length > 0) {
    console.error(`Theme contrast below minimum:\n${failures.join("\n")}`);
    process.exit(1);
  }
  const out = new URL("../src/styles/themes.generated.css", import.meta.url);
  writeFileSync(out, buildThemeCss());
  console.log(`Wrote ${fileURLToPath(out)}`);
}
