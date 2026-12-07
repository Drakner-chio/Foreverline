package app

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/config"
)

func TestRoundUploadsOwnDataOnce(t *testing.T) {
	var mu sync.Mutex
	got := map[string][]map[string]any{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer flu_test" {
			w.WriteHeader(401)
			return
		}
		switch r.URL.Path {
		case "/api/craftline/upload":
			b, _ := io.ReadAll(r.Body)
			var p map[string]any
			json.Unmarshal(b, &p)
			mu.Lock()
			got["craftline"] = append(got["craftline"], p)
			mu.Unlock()
			w.Write([]byte(`{"ok":true,"chars":1,"recipes":0}`))
		case "/api/ingame":
			w.Write([]byte(`{"paceline":{"ghosts":["PCL1^x"]}}`))
		default:
			w.WriteHeader(404)
		}
	}))
	defer srv.Close()

	game := t.TempDir()
	sv := filepath.Join(game, "WTF", "Account", "ALEX", "SavedVariables")
	os.MkdirAll(sv, 0o755)
	os.MkdirAll(filepath.Join(game, "Interface", "AddOns"), 0o755)
	file := filepath.Join(sv, "Craftline.lua")
	os.WriteFile(file, []byte(`CraftlineDB = { ["account"] = "me000001", ["chars"] = {
		["Drakner"] = { ["account"] = "me000001" }, ["Fremder"] = { ["account"] = "x" } } }`), 0o644)
	old := time.Now().Add(-time.Minute)
	os.Chtimes(file, old, old)
	os.WriteFile(filepath.Join(sv, "Paceline.lua"), []byte(`PacelineDB = { ["account"] = "me000001" }`), 0o644)
	os.Chtimes(filepath.Join(sv, "Paceline.lua"), old, old)

	cfg := config.LoadFrom(filepath.Join(t.TempDir(), "config.json"))
	cfg.Server, cfg.GameDir = srv.URL, game
	cfg.SetKey("flu_test")
	a := New(cfg, "test")
	a.Running = func() bool { return false }

	a.Round()
	a.Round() // unchanged file: no second upload
	if n := len(got["craftline"]); n != 1 {
		t.Fatalf("uploads: %d", n)
	}
	p := got["craftline"][0]
	if _, foreign := p["chars"].(map[string]any)["Fremder"]; foreign || p["src"] == "" {
		t.Fatalf("payload: %v", p)
	}
	var pace Status
	for _, s := range a.Statuses() {
		if s.Module == "Paceline" {
			pace = s
		}
	}
	if pace.State != StateNotLive {
		t.Fatalf("paceline status: %+v", pace)
	}
	if _, err := os.Stat(filepath.Join(game, "Interface", "AddOns", "ForeverlineData", "ForeverlineData.lua")); err != nil {
		t.Fatal("ForeverlineData not written")
	}

	// file changes -> new upload
	os.WriteFile(file, []byte(`CraftlineDB = { ["account"] = "me000001", ["chars"] = { ["Drakner"] = { ["account"] = "me000001", ["class"] = "WARRIOR" } } }`), 0o644)
	newer := time.Now().Add(-30 * time.Second)
	os.Chtimes(file, newer, newer)
	a.Round()
	if n := len(got["craftline"]); n != 2 {
		t.Fatalf("uploads after change: %d", n)
	}

	// switched off -> nothing
	cfg.Disabled = []string{"craftline"}
	a.UploadNow()
	a.Round()
	if n := len(got["craftline"]); n != 2 {
		t.Fatalf("uploaded although switched off: %d", n)
	}
}

func TestIngameWaitsForWow(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/ingame" {
			w.Write([]byte(`{"paceline":{"ghosts":[]}}`))
			return
		}
		w.WriteHeader(404)
	}))
	defer srv.Close()
	game := t.TempDir()
	os.MkdirAll(filepath.Join(game, "WTF", "Account", "A", "SavedVariables"), 0o755)
	cfg := config.LoadFrom(filepath.Join(t.TempDir(), "c.json"))
	cfg.Server, cfg.GameDir = srv.URL, game
	cfg.SetKey("k")
	a := New(cfg, "test")
	running := true
	a.Running = func() bool { return running }
	a.Round()
	if _, err := os.Stat(filepath.Join(game, "Interface", "AddOns", "ForeverlineData")); err == nil {
		t.Fatal("written while WoW runs")
	}
	running = false
	a.Round()
	if _, err := os.Stat(filepath.Join(game, "Interface", "AddOns", "ForeverlineData", "ForeverlineData.toc")); err != nil {
		t.Fatal("not written after WoW closed")
	}
}
