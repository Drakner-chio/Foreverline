package simline

import (
	"archive/zip"
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/Drakner-chio/Foreverline/desktop/internal/lua"
)

func pack(files map[string]string) []byte {
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	for n, c := range files {
		w, _ := z.Create(n)
		w.Write([]byte(c))
	}
	z.Close()
	return b.Bytes()
}

func TestInstallAndResults(t *testing.T) {
	dir := t.TempDir()
	if wrote, err := WriteResults(dir, map[string]any{}); wrote || err != nil {
		t.Fatal("no addon, no results", wrote, err)
	}
	addon := map[string]string{"Simline/Simline.toc": "## Title: x\r\n## Version: 0.4.0\r\n", "Simline/Core.lua": "a", "Simline/Results.lua": "SimlineResults = nil"}
	if err := Install(dir, pack(addon)); err != nil {
		t.Fatal(err)
	}
	if v := Installed(dir); v != "0.4.0" {
		t.Fatal("version", v)
	}
	chars := map[string]any{"Tést-Forever": map[string]any{"t": 5.0, "profiles": []any{map[string]any{"name": "a\"b"}}}}
	if wrote, err := WriteResults(dir, chars); !wrote || err != nil {
		t.Fatal(wrote, err)
	}
	if wrote, _ := WriteResults(dir, chars); wrote {
		t.Fatal("unchanged, but written")
	}
	addon["Simline/Simline.toc"] = "## Version: 0.5.0\n"
	if err := Install(dir, pack(addon)); err != nil || Installed(dir) != "0.5.0" {
		t.Fatal(err)
	}
	b, _ := os.ReadFile(filepath.Join(dir, "Simline", "Results.lua"))
	g, err := lua.ParseSavedVariables(b)
	if err != nil {
		t.Fatal(err)
	}
	r := g["SimlineResults"].(map[string]any)
	if r["app"] != true || r["chars"].(map[string]any)["Tést-Forever"] == nil {
		t.Fatal("results lost in the update:", string(b))
	}
}

func TestInstallRefusesStrangeFiles(t *testing.T) {
	for _, name := range []string{"Simline/../../evil.lua", "Other/x.lua", "/etc/x", `Simline/..\..\x`, "Simline/C:x"} {
		dir := filepath.Join(t.TempDir(), "AddOns")
		if err := Install(dir, pack(map[string]string{"Simline/Simline.toc": "## Version: 1", name: "x"})); err == nil {
			t.Error("installed", name)
		}
		if _, err := os.Stat(dir); err == nil {
			t.Error("something was written for", name)
		}
	}
	if err := Install(t.TempDir(), pack(map[string]string{"Simline/a.lua": "x"})); err == nil || !strings.Contains(err.Error(), "not the Simline addon") {
		t.Error(err)
	}
}
