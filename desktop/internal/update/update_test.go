package update

import "testing"

func TestNewer(t *testing.T) {
	for _, c := range []struct {
		a, b string
		want bool
	}{{"1.0.1", "1.0.0", true}, {"1.0.10", "1.0.9", true}, {"1.0.0", "1.0.0", false}, {"0.9", "1.0", false}, {"0.1.0", "dev", true}} {
		if got := Newer(c.a, c.b); got != c.want {
			t.Errorf("Newer(%q,%q) = %v", c.a, c.b, got)
		}
	}
}
