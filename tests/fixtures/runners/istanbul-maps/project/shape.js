class Shape {
  first(yes) {
    return yes ? 1 : 2;
  }

  middle(yes) {
    return yes ? 3 : 4;
  }

  last(yes) {
    return yes ? 5 : 6;
  }
}

new Shape().middle(globalThis.yes);
