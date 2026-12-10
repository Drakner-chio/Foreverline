//go:build !windows && !darwin

package system

import "os/exec"

func SetAutostart(on bool) error { return nil }
func Open(url string) error      { return exec.Command("xdg-open", url).Start() }
func FirstInstance() bool        { return true }
