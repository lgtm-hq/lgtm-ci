import { defineConfig } from "@playwright/test";

const port = 4321;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  timeout: 90_000,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : 4,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}/lgtm-ci/`,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "mobile", use: { browserName: "chromium", viewport: { width: 390, height: 844 } } },
    { name: "desktop", use: { browserName: "chromium", viewport: { width: 1280, height: 900 } } },
  ],
  webServer: {
    // Serves the built dist/ under the /lgtm-ci/ base, as GitHub Pages does.
    command: "bun run preview",
    url: `http://127.0.0.1:${port}/lgtm-ci/`,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
