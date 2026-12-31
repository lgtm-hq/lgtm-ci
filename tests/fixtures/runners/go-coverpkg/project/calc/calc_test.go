package calc

import "testing"

func TestDivide(t *testing.T) {
	if got, err := Divide(6, 3); err != nil || got != 2 {
		t.Fatalf("6 / 3 gave %d, %v", got, err)
	}
}
