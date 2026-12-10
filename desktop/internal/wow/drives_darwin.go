//go:build darwin

package wow

import (
	"os"
	"path/filepath"
)

// On the Mac the "drives" are the usual places for games.
func drives() []string {
	out := []string{"/Applications", "/Applications/Games", "/Users/Shared"}
	if home, err := os.UserHomeDir(); err == nil {
		out = append(out, filepath.Join(home, "Applications"), filepath.Join(home, "Games"), home)
	}
	return out
}
