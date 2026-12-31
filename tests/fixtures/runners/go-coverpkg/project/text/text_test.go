package text

import "testing"

func TestSum(t *testing.T) {
	if got := Sum(2, 2); got != "4" {
		t.Fatalf("expected 4, got %s", got)
	}
}
