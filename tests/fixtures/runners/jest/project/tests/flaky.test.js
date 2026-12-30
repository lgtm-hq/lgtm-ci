const { add } = require("../calc.js");

jest.retryTimes(1);
let attempts = 0;

test("adds", () => {
  expect(add(2, 2)).toBe(4);
});

test("passes on the second try", () => {
  attempts += 1;
  expect(attempts).toBeGreaterThan(1);
});
