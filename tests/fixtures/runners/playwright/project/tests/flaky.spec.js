import { expect, test } from "@playwright/test";

test("adds", () => {
  expect(2 + 2).toBe(4);
});

test("passes on the second try", () => {
  expect(test.info().retry).toBeGreaterThan(0);
});
