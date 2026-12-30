import { expect, test } from "bun:test";
import { add, divide } from "../calc.js";

test("adds", () => {
  expect(add(2, 2)).toBe(4);
});

test("divides", () => {
  expect(divide(6, 3)).toBe(2);
});

test("adds wrongly", () => {
  expect(add(2, 2)).toBe(5);
});

test.skip("is skipped", () => {
  expect(add(1, 1)).toBe(2);
});

test.todo("is still to be written");
