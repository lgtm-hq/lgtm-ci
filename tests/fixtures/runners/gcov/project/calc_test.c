#include <stdio.h>

#include "calc.h"

/* Print one result as a test tool would, and count a failure. */
static int check(const char *name, int passed) {
  printf("%s %s\n", passed ? "ok" : "not ok", name);
  return passed ? 0 : 1;
}

int main(void) {
  int quotient = 0;
  int failed = check("adds", add(2, 2) == 4);
  failed += check("divides", divide(6, 3, &quotient) == 0 && quotient == 2);
  printf("%d passed, %d failed\n", 2 - failed, failed);
  return failed;
}
