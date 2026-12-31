package demo

import "testing"

func TestDiscount(t *testing.T) {
got := Discount(200, 25)
if got != 200 {
t.Fatalf("expected 200, got %d", got)
}
}