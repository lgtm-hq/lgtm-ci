#include "calc.h"

int add(int left, int right) {
  return left + right;
}

int divide(int left, int right, int *result) {
  if (right == 0) {
    return 1;
  }
  *result = left / right;
  return 0;
}

int unused(int value) {
  return value * 2;
}
