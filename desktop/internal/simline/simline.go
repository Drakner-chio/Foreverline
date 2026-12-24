// Package simline installs the Simline addon (if the player wants that) and
// puts the finished sims into it.
package simline

import (
	"archive/zip"
	"bytes"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"

	"github.com/Drakner-chio/Foreverline/desktop/internal/ingame"
)

const (
	Folder  = "Simline"
	results = "Results.lua"
	maxSize = 20 << 20 // unpacked
)

// Installed tells the version of the addon in addonsDir ("" = not there).
func Installed(addonsDir string) string {
	toc, err := os.ReadFile(filepath.Join(addonsDir, Folder, Folder+".toc"))
	if err != nil {
		return ""
	}
	for _, line := range strings.Split(string(toc), "\n") {
		if v, ok := strings.CutPrefix(strings.TrimSpace(line), "## Version:"); ok {
			return strings.TrimSpace(v)
		}
	}
	return "0"
}

// Install unpacks the addon. Results that are already there stay.
// The caller must make sure WoW is not running.
func Install(addonsDir string, data []byte) error {
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	files, total := map[string][]byte{}, int64(0)
	for _, f := range z.File {
		if f.FileInfo().IsDir() {
			continue
		}
		name, ok := strings.CutPrefix(f.Name, Folder+"/")
		if !ok || !f.Mode().IsRegular() || !filepath.IsLocal(filepath.FromSlash(name)) || strings.ContainsAny(name, `\:`) {
			return errors.New("unexpected file in the download: " + f.Name)
		}
		r, err := f.Open()
		if err != nil {
			return err
		}
		b, err := io.ReadAll(io.LimitReader(r, maxSize-total+1))
		r.Close()
		if err != nil {
			return err
		}
		if total += int64(len(b)); total > maxSize {
			return errors.New("the download is too big")
		}
		files[name] = b
	}
	if files[Folder+".toc"] == nil {
		return errors.New("the download is not the Simline addon")
	}
	dir := filepath.Join(addonsDir, Folder)
	put := func(name string) error {
		path := filepath.Join(dir, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			return err
		}
		return ingame.AtomicWrite(path, files[name])
	}
	for name := range files {
		if name == Folder+".toc" {
			continue
		}
		if _, err := os.Stat(filepath.Join(dir, results)); name == results && err == nil {
			continue
		}
		if err := put(name); err != nil {
			return err
		}
	}
	return put(Folder + ".toc") // last: it holds the version, so a broken-off install is repeated
}

// WriteResults puts the sims into the addon, if it is installed and something changed.
// The game reads the file only at a /reload, so this is fine while it runs.
func WriteResults(addonsDir string, chars map[string]any) (bool, error) {
	if Installed(addonsDir) == "" {
		return false, nil
	}
	path := filepath.Join(addonsDir, Folder, results)
	body := ingame.Global("SimlineResults", map[string]any{"format": 1.0, "app": true, "chars": chars})
	if old, err := os.ReadFile(path); err == nil && bytes.Equal(old, body) {
		return false, nil
	}
	return true, ingame.AtomicWrite(path, body)
}
