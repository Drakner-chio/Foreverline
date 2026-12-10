//go:build darwin

package wow

import (
	"os/exec"
	"path/filepath"
	"strings"
)

// Running tells whether a WoW client process is running.
func Running() bool {
	out, err := exec.Command("/bin/ps", "-axo", "comm=").Output()
	if err != nil {
		return false
	}
	for _, line := range strings.Split(string(out), "\n") {
		name := strings.ToLower(filepath.Base(strings.TrimSpace(line)))
		if strings.Contains(name, "launcher") || strings.Contains(name, "battle.net") || strings.Contains(name, "helper") {
			continue
		}
		if strings.HasPrefix(name, "world of warcraft") || strings.HasPrefix(name, "wow") {
			return true
		}
	}
	return false
}
