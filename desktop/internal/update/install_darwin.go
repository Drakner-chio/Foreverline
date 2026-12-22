//go:build darwin

package update

import (
	"archive/zip"
	"bytes"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

// bundle is the Foreverline.app the program runs from.
func bundle() (string, error) {
	exe, err := os.Executable()
	if err != nil {
		return "", err
	}
	app := filepath.Dir(filepath.Dir(filepath.Dir(exe))) // …/Foreverline.app/Contents/MacOS/Foreverline
	if !strings.HasSuffix(app, ".app") || strings.Contains(app, "/AppTranslocation/") {
		return "", ErrManual
	}
	return app, nil
}

// Install unpacks the new Foreverline.app next to the running one, swaps them and starts it.
// CanInstall reports whether the release has the files to install itself here.
func CanInstall(r *Release) bool {
	return r != nil && r.Assets["Foreverline-mac.zip"] != "" && r.Assets["Foreverline-mac.zip.sha256"] != ""
}

func Install(r *Release) error {
	app, err := bundle()
	if err != nil {
		return err
	}
	b, err := r.download("Foreverline-mac.zip", 300<<20)
	if err != nil {
		return err
	}
	tmp, err := os.MkdirTemp(filepath.Dir(app), ".foreverline-update-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	if err := unzip(b, tmp); err != nil {
		return err
	}
	fresh := filepath.Join(tmp, "Foreverline.app")
	if _, err := os.Stat(filepath.Join(fresh, "Contents", "MacOS", "Foreverline")); err != nil {
		return errors.New("the download has no Foreverline.app")
	}
	old := app + ".old"
	os.RemoveAll(old)
	if err := os.Rename(app, old); err != nil {
		return err
	}
	if err := os.Rename(fresh, app); err != nil {
		os.Rename(old, app)
		return err
	}
	return exec.Command("/usr/bin/open", "-n", app, "--args", "--background", "--after-update").Start()
}

func unzip(b []byte, dst string) error {
	zr, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		return err
	}
	for _, f := range zr.File {
		p := filepath.Join(dst, f.Name)
		if !strings.HasPrefix(p, filepath.Clean(dst)+string(os.PathSeparator)) {
			return errors.New("bad path in the download")
		}
		if f.FileInfo().IsDir() {
			os.MkdirAll(p, 0o755)
			continue
		}
		if f.Mode()&os.ModeSymlink != 0 {
			continue // the app has no links; never follow any
		}
		os.MkdirAll(filepath.Dir(p), 0o755)
		rc, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(p, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, f.Mode().Perm()|0o600)
		if err == nil {
			_, err = io.Copy(out, io.LimitReader(rc, 300<<20))
			out.Close()
		}
		rc.Close()
		if err != nil {
			return err
		}
	}
	return nil
}

// Cleanup removes what an update left behind.
func Cleanup() {
	if app, err := bundle(); err == nil {
		os.RemoveAll(app + ".old")
	}
}
