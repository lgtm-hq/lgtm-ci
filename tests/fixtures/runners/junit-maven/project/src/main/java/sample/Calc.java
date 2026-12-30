package sample;

/** The sample class the JUnit and JaCoCo runner fixtures measure. */
public final class Calc {
  private Calc() {}

  /** Return the sum. */
  public static int add(int left, int right) {
    return left + right;
  }

  /** Return the quotient; refuse a zero divisor. */
  public static int divide(int left, int right) {
    if (right == 0) {
      throw new ArithmeticException("division by zero");
    }
    return left / right;
  }

  /** Stay uncalled, so that no test covers it. */
  public static int unused(int value) {
    return value * 2;
  }
}
