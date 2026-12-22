// Foreverline app: uploads your own addon data to foreverline.de and writes
// the ForeverlineData addon. Lives in the notification area.
package main

import (
	"context"
	"flag"
	"io"
	"log"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"fyne.io/systray"

	"github.com/Drakner-chio/Foreverline/desktop/internal/app"
	"github.com/Drakner-chio/Foreverline/desktop/internal/config"
	"github.com/Drakner-chio/Foreverline/desktop/internal/system"
	"github.com/Drakner-chio/Foreverline/desktop/internal/ui"
	"github.com/Drakner-chio/Foreverline/desktop/internal/update"
	"github.com/Drakner-chio/Foreverline/desktop/internal/wow"
)

var version = "dev" // set by the build: -ldflags "-X main.version=1.0.0"

func setupLog() {
	dir := config.Dir()
	os.MkdirAll(dir, 0o700)
	path := filepath.Join(dir, "foreverline.log")
	if st, err := os.Stat(path); err == nil && st.Size() > 1<<20 {
		os.Rename(path, path+".old")
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		return
	}
	log.SetOutput(io.MultiWriter(f))
	log.SetFlags(log.LstdFlags)
}

func main() {
	background := flag.Bool("background", false, "start without opening the settings")
	afterUpdate := flag.Bool("after-update", false, "started by the updater")
	flag.Parse()
	setupLog()

	first := system.FirstInstance()
	for i := 0; !first && *afterUpdate && i < 30; i++ { // the old version is still closing
		time.Sleep(500 * time.Millisecond)
		first = system.FirstInstance()
	}
	if !first {
		// already running: just show its settings
		if url, err := os.ReadFile(filepath.Join(config.Dir(), "ui.url")); err == nil {
			system.Open(strings.TrimSpace(string(url)))
		}
		return
	}

	cfg, err := config.Load()
	if err != nil {
		log.Print("settings: ", err)
	}
	if cfg.Autostart == nil { // first start: autostart on by default
		system.SetAutostart(true)
	}
	log.Printf("Foreverline app %s starting", version)
	update.Cleanup()

	a := app.New(cfg, version)
	srv, err := ui.Start(a, cfg)
	if err != nil {
		log.Fatal("settings page: ", err)
	}

	var upd struct {
		sync.Mutex
		v, url  string
		rel     *update.Release
		running bool
		failed  string // version whose automatic install failed: left to the menu / settings page
	}
	srv.Update = func() (string, string) { upd.Lock(); defer upd.Unlock(); return upd.v, upd.url }
	var quit func()
	// install downloads the new version, swaps it in and restarts; on any problem
	// the release page opens so the update can be done by hand (not when it ran on its own).
	var install func(auto bool)
	install = func(auto bool) {
		upd.Lock()
		r, busy := upd.rel, upd.running
		upd.running = r != nil
		upd.Unlock()
		if r == nil || busy {
			return
		}
		log.Printf("installing version %s", r.Version)
		if err := update.Install(r); err != nil {
			log.Print("update: ", err)
			upd.Lock()
			upd.running = false
			if auto {
				upd.failed = r.Version
			}
			upd.Unlock()
			if !auto {
				system.Open(r.URL)
			}
			return
		}
		log.Print("update installed, restarting")
		if quit != nil {
			quit()
		}
		os.Exit(0)
	}
	srv.Install = func() { go install(false) }

	onReady := func() {
		setTrayIcon()
		systray.SetTooltip("Foreverline")
		mStatus := systray.AddMenuItem("Starting …", "")
		mStatus.Disable()
		mUpdate := systray.AddMenuItem("", "")
		mUpdate.Hide()
		systray.AddSeparator()
		mSettings := systray.AddMenuItem("Settings and status", "")
		mUpload := systray.AddMenuItem("Upload now", "")
		mSite := systray.AddMenuItem("Open foreverline.de", "")
		systray.AddSeparator()
		mQuit := systray.AddMenuItem("Quit", "")

		refresh := func() {
			if p := a.Problem(); p != "" {
				mStatus.SetTitle("⚠ " + p)
				systray.SetTooltip("Foreverline – " + p)
			} else {
				mStatus.SetTitle("✓ All good")
				systray.SetTooltip("Foreverline – all good")
			}
			upd.Lock()
			if upd.v != "" {
				mUpdate.SetTitle("Install version " + upd.v)
				mUpdate.Show()
			}
			upd.Unlock()
		}
		a.Changed = refresh

		ctx, cancel := context.WithCancel(context.Background())
		quit = func() { cancel(); systray.Quit() }
		go a.Run(ctx)
		// Updates: look once an hour; a new version installs itself as soon as WoW is closed
		// (the app restarts in a second). If that fails, the menu and the settings page offer it.
		go func() {
			next := time.Duration(0)
			for {
				select {
				case <-ctx.Done():
					return
				case <-time.After(next):
				}
				next = time.Hour
				upd.Lock()
				known := upd.rel
				upd.Unlock()
				if known == nil {
					if r, err := update.Check(version); err == nil && r != nil {
						upd.Lock()
						upd.v, upd.url, upd.rel = r.Version, r.URL, r
						upd.Unlock()
						refresh()
						known = r
					}
				}
				if known == nil {
					continue
				}
				upd.Lock()
				failed := upd.failed == known.Version
				upd.Unlock()
				if failed || !update.CanInstall(known) {
					continue
				}
				if wow.Running() || a.Busy() {
					next = 5 * time.Minute // try again when the game is closed
					continue
				}
				install(true)
			}
		}()
		if !*background || cfg.Key() == "" {
			system.Open(srv.URL)
		}
		go func() {
			for {
				select {
				case <-mSettings.ClickedCh:
					system.Open(srv.URL)
				case <-mUpload.ClickedCh:
					a.UploadNow()
				case <-mSite.ClickedCh:
					system.Open("https://foreverline.de/")
				case <-mUpdate.ClickedCh:
					mUpdate.SetTitle("Installing …")
					go install(false)
				case <-mQuit.ClickedCh:
					cancel()
					systray.Quit()
					return
				}
			}
		}()
	}
	systray.Run(onReady, func() { log.Print("quit") })
}
