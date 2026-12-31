import { expect, test } from "vitest";

let runs = 0;

test("says all that is wrong", () => {
  expect.soft(403).toBe(200);
  expect.soft("denied").toBe("granted");
});

test("fails in another way each time", { retry: 1 }, () => {
  runs += 1;
  expect(runs).toBe(0);
});
