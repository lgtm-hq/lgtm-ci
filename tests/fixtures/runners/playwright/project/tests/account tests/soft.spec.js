import { expect, test } from "@playwright/test";

test("[beta] says all that is wrong", () => {
  expect.soft(403).toBe(200);
  expect.soft("denied").toBe("granted");
});
