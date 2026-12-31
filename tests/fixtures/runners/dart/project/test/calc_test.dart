import 'package:calc/calc.dart';
import 'package:test/test.dart';

void main() {
  test('adds', () {
    expect(add(2, 2), 4);
  });

  test('divides', () {
    expect(divide(6, 3), 2);
  });
}
