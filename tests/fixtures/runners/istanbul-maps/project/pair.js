class Pair {
  first(yes) {
    return yes ? 1 : 2;
  }

  last(yes) {
    return yes ? 5 : 6;
  }
}

new Pair().last(globalThis.yes);
