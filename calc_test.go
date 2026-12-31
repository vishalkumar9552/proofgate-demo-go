package demo

import "testing"

func TestDiscount(t *testing.T) {
	got := Discount(200, 25)
	if got != 150 {
		t.Fatalf("expected 150, got %d", got)
	}
}
