// Package text uses package calc, so its tests cover calc a second time.
package text

import (
	"strconv"

	"example.com/multi/calc"
)

// Sum returns the sum as text.
func Sum(left, right int) string {
	return strconv.Itoa(calc.Add(left, right))
}

// Shout stays uncalled, so that no test covers it.
func Shout(word string) string {
	return word + "!"
}
