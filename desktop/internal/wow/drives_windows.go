package wow

import "os"

func drives() []string {
	var out []string
	for c := 'C'; c <= 'H'; c++ {
		d := string(c) + `:\`
		if _, err := os.Stat(d); err == nil {
			out = append(out, d)
		}
	}
	return out
}
