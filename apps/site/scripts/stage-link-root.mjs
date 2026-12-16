#!/usr/bin/env node
/**
 * Stage dist/ under .link-root/lgtm-ci/ for the offline link check.
 *
 * The built pages link with root-relative paths that include the project base
 * (/lgtm-ci/docs/...). Lychee resolves those against its --root-dir, so the
 * check needs a root whose lgtm-ci/ directory is the site, as on GitHub Pages.
 */
import { cpSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { SITE_BASE } from "../src/lib/contract.mjs";

const dist = fileURLToPath(new URL("../dist/", import.meta.url));
const root = fileURLToPath(new URL("../.link-root/", import.meta.url));
rmSync(root, { recursive: true, force: true });
cpSync(dist, `${root}${SITE_BASE.replace(/^\//, "")}`, { recursive: true });
console.log(`Staged dist/ at .link-root${SITE_BASE}/ for the link check`);
