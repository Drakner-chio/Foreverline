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
	}
	srv.Update = func() (string, string) { upd.Lock(); defer upd.Unlock(); return upd.v, upd.url }
	var quit func()
	// install downloads the new version, swaps it in and restarts; on any problem
	// the release page opens so the update can be done by hand.
	install := func() {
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
			upd.Unlock()
			system.Open(r.URL)
			return
		}
		log.Print("update installed, restarting")
		if quit != nil {
			quit()
		}
		os.Exit(0)
	}
	srv.Install = func() { go install() }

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
		go func() {
			for {
				if r, err := update.Check(version); err == nil && r != nil {
					upd.Lock()
					upd.v, upd.url, upd.rel = r.Version, r.URL, r
					upd.Unlock()
					refresh()
				}
				select {
				case <-ctx.Done():
					return
				case <-time.After(12 * time.Hour):
				}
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
					go install()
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
