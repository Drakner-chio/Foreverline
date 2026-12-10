package main

import (
	_ "embed"

	"fyne.io/systray"
)

//go:embed icon.ico
var icon []byte

func setTrayIcon() {
	systray.SetIcon(icon)
	systray.SetTitle("Foreverline")
}
