import assert from "node:assert/strict";
import { test } from "node:test";
import { add, divide } from "../calc.js";

test("adds", () => {
  assert.equal(add(2, 2), 4);
});

test("divides", () => {
  assert.equal(divide(6, 3), 2);
});

test("adds wrongly", () => {
  assert.equal(add(2, 2), 5);
});

test("is skipped", { skip: "not on this platform" }, () => {
  assert.equal(add(1, 1), 2);
});

test.todo("is still to be written");
