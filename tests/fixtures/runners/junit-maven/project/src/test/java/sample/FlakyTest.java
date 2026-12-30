package sample;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class FlakyTest {
  private static int attempts = 0;

  @Test
  void adds() {
    assertEquals(4, Calc.add(2, 2));
  }

  @Test
  void passesOnSecondTry() {
    attempts += 1;
    assertTrue(attempts > 1, "first attempt");
  }
}
