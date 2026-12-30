import { expect, test } from "vitest";
import { add } from "../calc.js";

let attempts = 0;

test("adds", () => {
  expect(add(2, 2)).toBe(4);
});

test("passes on the second try", { retry: 1 }, () => {
  attempts += 1;
  expect(attempts).toBeGreaterThan(1);
});
