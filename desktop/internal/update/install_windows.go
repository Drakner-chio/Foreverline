//go:build windows

package update

import (
	"os"
	"os/exec"
)

// Install replaces Foreverline.exe with the new release and starts it.
// Windows lets a running program be renamed, not overwritten: the old file
// becomes Foreverline.exe.old and is removed at the next start (Cleanup).
func Install(r *Release) error {
	b, err := r.download("Foreverline.exe", 200<<20)
	if err != nil {
		return err
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	tmp := exe + ".new"
	if err := os.WriteFile(tmp, b, 0o755); err != nil {
		return err
	}
	os.Remove(exe + ".old")
	if err := os.Rename(exe, exe+".old"); err != nil {
		os.Remove(tmp)
		return err
	}
	if err := os.Rename(tmp, exe); err != nil {
		os.Rename(exe+".old", exe)
		return err
	}
	return exec.Command(exe, "--background", "--after-update").Start()
}

// Cleanup removes what an update left behind.
func Cleanup() {
	if exe, err := os.Executable(); err == nil {
		os.Remove(exe + ".old")
	}
}
