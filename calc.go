package demo

// Discount returns the discounted price after applying pct (0-100).
func Discount(price int, pct int) int {
	if pct < 0 || pct > 100 {
		return price
	}
	return price - (price*pct)/100
}
