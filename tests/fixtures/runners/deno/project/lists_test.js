import { doubled } from "./lists.js";

Deno.test("doubles", () => {
  if (doubled([1, 2]).join() !== "2,4") {
    throw new Error("1 and 2 are not doubled");
  }
});
