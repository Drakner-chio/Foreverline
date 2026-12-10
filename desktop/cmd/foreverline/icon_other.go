//go:build !windows

package main

import (
	_ "embed"

	"fyne.io/systray"
)

// A black line on transparent ground: macOS tints it to fit the menu bar.
//
//go:embed tray.png
var trayIcon []byte

func setTrayIcon() { systray.SetTemplateIcon(trayIcon, trayIcon) }
