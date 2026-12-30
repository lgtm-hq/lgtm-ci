import { defineConfig } from "@playwright/test";

const out = process.env.OUT;

// No browser: the tests use no page, so the run needs no download.
export default defineConfig({
  testDir: "tests",
  retries: 1,
  workers: 1,
  reporter: [
    ["list"],
    ["json", { outputFile: `${out}/playwright-report.json` }],
    ["junit", { outputFile: `${out}/junit.xml` }],
  ],
});
