package app

import (
	"archive/zip"
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/config"
)

func TestSimlineFromUploadToAddon(t *testing.T) {
	answer, asked, sent := `{"pending":1,"online":true,"chars":{}}`, 0, ""
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/simline/upload":
			b, _ := io.ReadAll(r.Body)
			sent = string(b)
			w.Write([]byte(`{"ok":true,"chars":1,"queued":1}`))
		case "/api/simline/results":
			asked++
			w.Write([]byte(answer))
		default:
			w.WriteHeader(404)
		}
	}))
	defer srv.Close()
	game := t.TempDir()
	sv := filepath.Join(game, "WTF", "Account", "ALEX", "SavedVariables")
	os.MkdirAll(sv, 0o755)
	os.MkdirAll(filepath.Join(game, "Interface", "AddOns"), 0o755)
	file := filepath.Join(sv, "Simline.lua")
	os.WriteFile(file, []byte(`SimlineDB = { ["export"] = { ["A-R"] = "SIMLINE1;key=A-R;t=99;items=1:0:0:b", ["B-R"] = "SIMLINE1;key=B-R;t=1;items=" },
		["chars"] = { ["A-R"] = { ["share"] = true }, ["B-R"] = { ["share"] = false } } }`), 0o644)
	old := time.Now().Add(-time.Minute)
	os.Chtimes(file, old, old)

	cfg := config.LoadFrom(filepath.Join(t.TempDir(), "config.json"))
	cfg.Server, cfg.GameDir = srv.URL, game
	cfg.SetKey("flu_test")
	a := New(cfg, "test")
	running := false
	a.Running = func() bool { return running }
	a.NewAddon = func(have string) (string, []byte, error) {
		if have == "0.4.0" {
			return "", nil, nil
		}
		var b bytes.Buffer
		z := zip.NewWriter(&b)
		w, _ := z.Create("Simline/Simline.toc")
		w.Write([]byte("## Version: 0.4.0\n"))
		z.Close()
		return "0.4.0", b.Bytes(), nil
	}
	results := filepath.Join(game, "Interface", "AddOns", "Simline", "Results.lua")

	a.Round() // the box is not ticked: no addon, nothing written
	if _, err := os.Stat(filepath.Dir(results)); err == nil || asked != 0 {
		t.Fatal("installed without being asked")
	}
	if !strings.Contains(sent, `"A-R":"SIMLINE1;key=A-R;items=1:0:0:b"`) || strings.Contains(sent, "B-R") {
		t.Fatal("upload:", sent)
	}
	cfg.SimlineAddon = true
	running = true
	a.Round()
	if _, err := os.Stat(filepath.Dir(results)); err == nil {
		t.Fatal("installed while WoW runs")
	}
	running = false
	a.Round()
	if b, _ := os.ReadFile(results); !strings.Contains(string(b), `["app"] = true`) {
		t.Fatal("results file missing", a.SimlineMessage())
	}
	running = true // results come while the game runs
	answer = `{"pending":0,"online":true,"chars":{"A-R":{"t":5,"profiles":[]}}}`
	a.Round()
	if b, _ := os.ReadFile(results); !strings.Contains(string(b), "A-R") {
		t.Fatal("result not written")
	}
	n := asked
	a.Round()
	if asked != n {
		t.Fatal("asked again although nothing is on its way")
	}
}
