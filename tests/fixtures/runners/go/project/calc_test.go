package calc

import (
	"os"
	"testing"
)

func TestAdd(t *testing.T) {
	if Add(2, 2) != 4 {
		t.Fatal("2 + 2 is not 4")
	}
}

func TestDivide(t *testing.T) {
	if got, err := Divide(6, 3); err != nil || got != 2 {
		t.Fatalf("6 / 3 gave %d, %v", got, err)
	}
}

func TestAddWrongly(t *testing.T) {
	if got := Add(2, 2); got != 5 {
		t.Fatalf("expected 5, got %d", got)
	}
}

func TestIsSkipped(t *testing.T) {
	t.Skip("not on this platform")
}

// TestPassesOnSecondTry fails until the marker file of its first run exists.
func TestPassesOnSecondTry(t *testing.T) {
	marker := os.Getenv("FLAKY_MARKER")
	if _, err := os.Stat(marker); err != nil {
		if err := os.WriteFile(marker, nil, 0o600); err != nil {
			t.Fatal(err)
		}
		t.Fatal("first attempt")
	}
}
