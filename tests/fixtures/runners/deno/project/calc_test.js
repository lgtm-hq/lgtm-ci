import { add, divide } from "./calc.js";

Deno.test("adds", () => {
  if (add(2, 2) !== 4) {
    throw new Error("2 + 2 is not 4");
  }
});

Deno.test("divides", () => {
  if (divide(6, 3) !== 2) {
    throw new Error("6 / 3 is not 2");
  }
});
