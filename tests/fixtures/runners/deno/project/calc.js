/** The sample module the Deno coverage fixtures measure. */
export function add(left, right) {
  return left + right;
}

export function divide(left, right) {
  if (right === 0) {
    throw new Error("division by zero");
  }
  return left / right;
}

export function unused(value) {
  return value * 2;
}
