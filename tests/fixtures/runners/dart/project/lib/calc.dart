/// The sample library the Dart coverage fixtures measure.
int add(int left, int right) {
  return left + right;
}

double divide(int left, int right) {
  if (right == 0) {
    throw ArgumentError('division by zero');
  }
  return left / right;
}

int unused(int value) {
  return value * 2;
}
