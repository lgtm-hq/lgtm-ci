function add(left, right) {
  return left + right;
}

function divide(left, right) {
  if (right === 0) {
    throw new Error("division by zero");
  }
  return left / right;
}

function unused(value) {
  return value * 2;
}

module.exports = { add, divide, unused };
