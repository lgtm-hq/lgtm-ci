package sample;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class CalcTest {
  @Test
  void divides() {
    assertEquals(2, Calc.divide(6, 3));
  }
}
