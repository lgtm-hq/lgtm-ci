import base from "./playwright.config.js";

const [list, json, [junit, options]] = base.reporter;

// The name of the project stands in front of every test in JUnit.
export default {
  ...base,
  testDir: "tests/account tests",
  retries: 0,
  reporter: [list, json, [junit, { ...options, includeProjectInTestName: true }]],
  projects: [{ name: "desktop chrome" }],
};
