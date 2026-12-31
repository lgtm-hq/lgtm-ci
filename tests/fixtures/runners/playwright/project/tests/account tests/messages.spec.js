import { expect, test } from "@playwright/test";

test("loads the settings", () => {
  const why = new Error("missing key", { cause: new Error("empty file") });
  throw new Error("could not load", { cause: why });
});

test.describe("closed accounts", () => {
  test("are refused", () => {
    const status = 403;
    expect(status).toBe(200);
  });

  test("an account that was closed by its owner cannot be opened again by anybody else, whatever role that person may have", () => {
    const status = 404;
    expect(status).toBe(200);
  });
});
