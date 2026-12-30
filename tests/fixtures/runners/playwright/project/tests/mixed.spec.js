import { expect, test } from "@playwright/test";

test("adds", () => {
  expect(2 + 2).toBe(4);
});

test("adds wrongly", () => {
  expect(2 + 2).toBe(5);
});

test("passes on the second try", () => {
  expect(test.info().retry).toBeGreaterThan(0);
});

test.skip("is skipped", () => {
  expect(1 + 1).toBe(2);
});
