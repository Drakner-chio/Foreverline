// Package ui serves the settings page on 127.0.0.1 (a random port, and a
// random token in every URL, so no web page and no other user can use it).
package ui

import (
	"crypto/rand"
	"embed"
	"encoding/hex"
	"html/template"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/addons"
	"github.com/Drakner-chio/Foreverline/desktop/internal/app"
	"github.com/Drakner-chio/Foreverline/desktop/internal/config"
	"github.com/Drakner-chio/Foreverline/desktop/internal/system"
	"github.com/Drakner-chio/Foreverline/desktop/internal/wow"
)

//go:embed page.html
var files embed.FS

var describe = map[string]string{
	"craftline":  "Your own characters, their professions and recipes, and material prices.",
	"gatherline": "Only routes you marked “Share on Foreverline” in Gatherline.",
	"namescore":  "Your own characters, the ratings they gave and your opt-out setting – never other players' votes.",
	"paceline":   "Your own runs, unless you set them private or switched sharing off in Paceline.",
	"heatline":   "Where your shared characters have been in the game world (heatmap, activities of the last 30 days).",
	"gearshare":  "Your characters' wish lists and the drops you saw in instances – each switchable in GearShare.",
	"simline":    "What your characters wear and have in bags and bank, and their talents, to find their best sets. Only you see the results. Leave a character out with /simline share off.",
}

type Server struct {
	App     *app.App
	Cfg     *config.Config
	URL     string
	token   string
	addr    string
	tmpl    *template.Template
	Update  func() (string, string) // version, url of a newer release
	Install func()                  // download and install it, then restart
}

func Start(a *app.App, cfg *config.Config) (*Server, error) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	b := make([]byte, 16)
	rand.Read(b)
	s := &Server{App: a, Cfg: cfg, token: hex.EncodeToString(b), addr: ln.Addr().String()}
	s.URL = "http://" + s.addr + "/" + s.token + "/"
	s.tmpl = template.Must(template.New("page.html").Funcs(template.FuncMap{
		"ago": func(t time.Time) string {
			if t.IsZero() {
				return ""
			}
			return t.Format("15:04")
		},
	}).ParseFS(files, "page.html"))
	mux := http.NewServeMux()
	mux.HandleFunc("/"+s.token+"/", s.handle)
	srv := &http.Server{Handler: s.guard(mux), ReadHeaderTimeout: 10 * time.Second}
	go srv.Serve(ln)
	os.MkdirAll(config.Dir(), 0o700)
	os.WriteFile(filepath.Join(config.Dir(), "ui.url"), []byte(s.URL), 0o600)
	return s, nil
}

// guard refuses requests that do not come for exactly our address (DNS rebinding).
func (s *Server) guard(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != s.addr {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Cache-Control", "no-store")
		h.ServeHTTP(w, r)
	})
}

type moduleRow struct {
	ID, Name, What string
	On             bool
}

func (s *Server) handle(w http.ResponseWriter, r *http.Request) {
	path := strings.TrimPrefix(r.URL.Path, "/"+s.token)
	if r.Method == http.MethodPost {
		r.ParseForm()
		switch path {
		case "/save":
			s.save(r)
		case "/upload":
			s.App.UploadNow()
			time.Sleep(300 * time.Millisecond)
		case "/open-site":
			system.Open(strings.TrimRight(s.Cfg.ServerURL(), "/") + "/me")
		case "/open-log":
			system.Open(config.Dir())
		case "/install-update":
			if s.Install != nil {
				s.Install()
			}
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Write([]byte(`<!doctype html><meta charset="utf-8"><title>Foreverline</title><body style="font:16px system-ui;padding:40px;background:#0d1117;color:#e6edf3">` +
				`<h2>Installing the update …</h2><p>The app restarts by itself in a few seconds. This page can be closed – the settings open again from the app's icon.</p></body>`))
			return
		}
		http.Redirect(w, r, s.URL+"?saved=1", http.StatusSeeOther)
		return
	}
	if path != "/" {
		http.NotFound(w, r)
		return
	}
	var mods []moduleRow
	for _, m := range addons.All {
		mods = append(mods, moduleRow{m.ID, m.Name, describe[m.ID], s.Cfg.Enabled(m.ID)})
	}
	var upd struct{ Version, URL string }
	if s.Update != nil {
		upd.Version, upd.URL = s.Update()
	}
	data := map[string]any{
		"Version": s.App.Version, "Saved": r.URL.Query().Get("saved") != "",
		"HasKey": s.Cfg.Key() != "", "Server": s.Cfg.ServerURL(), "Mac": runtime.GOOS == "darwin",
		"GameDir": s.Cfg.GameDir, "GameOK": wow.IsGameDir(s.Cfg.GameDir), "Candidates": wow.Candidates(),
		"Modules": mods, "Statuses": s.App.Statuses(), "Problem": s.App.Problem(),
		"InGame": s.App.InGameMessage(), "Autostart": s.Cfg.AutostartOn(), "Update": upd,
		"SimlineAddon": s.Cfg.SimlineAddon, "SimlineMsg": s.App.SimlineMessage(),
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	if err := s.tmpl.Execute(w, data); err != nil {
		log.Print(err)
	}
}

func (s *Server) save(r *http.Request) {
	if key := strings.TrimSpace(r.FormValue("key")); key != "" {
		if err := s.Cfg.SetKey(key); err != nil {
			log.Print("cannot store key: ", err)
		}
	}
	if r.FormValue("forget_key") == "1" {
		s.Cfg.SetKey("")
	}
	if dir := strings.TrimSpace(r.FormValue("gamedir")); dir != "" {
		s.Cfg.GameDir = filepath.Clean(strings.Trim(dir, `"`))
	}
	var off []string
	for _, m := range addons.All {
		if r.FormValue("mod_"+m.ID) != "1" {
			off = append(off, m.ID)
		}
	}
	s.Cfg.Disabled = off
	on := r.FormValue("autostart") == "1"
	s.Cfg.Autostart = &on
	s.Cfg.SimlineAddon = r.FormValue("simline_addon") == "1"
	if err := system.SetAutostart(on); err != nil {
		log.Print("autostart: ", err)
	}
	if err := s.Cfg.Save(); err != nil {
		log.Print("save settings: ", err)
	}
	s.App.UploadNow()
	time.Sleep(300 * time.Millisecond)
}
