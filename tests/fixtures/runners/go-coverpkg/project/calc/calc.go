// Package calc is measured by its own tests and by those of package text.
package calc

import "errors"

// Add returns the sum.
func Add(left, right int) int {
	return left + right
}

// Divide returns the quotient and refuses a zero divisor.
func Divide(left, right int) (int, error) {
	if right == 0 {
		return 0, errors.New("division by zero")
	}
	return left / right, nil
}

// Unused stays uncalled, so that no test covers it.
func Unused(value int) int {
	return value * 2
}
