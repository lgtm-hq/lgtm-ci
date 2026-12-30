package sample;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Disabled;
import org.junit.jupiter.api.Test;

class MixedTest {
  @Test
  void adds() {
    assertEquals(4, Calc.add(2, 2));
  }

  @Test
  void divides() {
    assertEquals(2, Calc.divide(6, 3));
  }

  @Test
  void addsWrongly() {
    assertEquals(5, Calc.add(2, 2));
  }

  @Test
  void throwsUnexpectedly() {
    assertEquals(0, Calc.divide(1, 0));
  }

  @Test
  @Disabled("not on this platform")
  void isSkipped() {
    assertEquals(2, Calc.add(1, 1));
  }
}
