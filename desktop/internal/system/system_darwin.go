//go:build darwin

package system

import (
	"errors"
	"fmt"
	"html"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

const agentLabel = "de.foreverline.app"

func agentPath() string {
	home, _ := os.UserHomeDir()
	return filepath.Join(home, "Library", "LaunchAgents", agentLabel+".plist")
}

// SetAutostart adds or removes a LaunchAgent that starts the app at login.
func SetAutostart(on bool) error {
	if !on {
		err := os.Remove(agentPath())
		if os.IsNotExist(err) {
			return nil
		}
		return err
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	if strings.Contains(exe, "/AppTranslocation/") {
		// started straight from the download: macOS runs it from a temporary place
		return errors.New("move Foreverline.app to your Applications folder first, then start it again")
	}
	plist := fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key><string>%s</string>
	<key>ProgramArguments</key><array><string>%s</string><string>--background</string></array>
	<key>RunAtLoad</key><true/>
	<key>ProcessType</key><string>Interactive</string>
</dict>
</plist>
`, agentLabel, html.EscapeString(exe))
	if err := os.MkdirAll(filepath.Dir(agentPath()), 0o755); err != nil {
		return err
	}
	return os.WriteFile(agentPath(), []byte(plist), 0o644)
}

// Open shows a URL in the default browser.
func Open(url string) error { return exec.Command("/usr/bin/open", url).Start() }

var lock *os.File

// FirstInstance is false if the app already runs for this user.
func FirstInstance() bool {
	base, err := os.UserConfigDir()
	if err != nil {
		return true
	}
	dir := filepath.Join(base, "Foreverline")
	os.MkdirAll(dir, 0o700)
	f, err := os.OpenFile(filepath.Join(dir, "app.lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return true
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return false
	}
	lock = f
	return true
}
