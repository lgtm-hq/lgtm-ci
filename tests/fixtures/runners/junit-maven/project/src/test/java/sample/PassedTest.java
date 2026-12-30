package sample;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class PassedTest {
  @Test
  void adds() {
    assertEquals(4, Calc.add(2, 2));
  }

  @Test
  void divides() {
    assertEquals(2, Calc.divide(6, 3));
  }
}
