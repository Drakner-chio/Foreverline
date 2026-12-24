package update

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Only files from the releases of the app and of Simline are installed.
var allowed = []string{
	"https://github.com/Drakner-chio/Foreverline/releases/download/",
	"https://github.com/Drakner-chio/Simline/releases/download/",
}

var ErrManual = errors.New("this update has to be installed by hand")

// fetch downloads one release file (GitHub redirects to its storage; that's fine).
func fetch(url string, max int64) ([]byte, error) {
	ok := false
	for _, p := range allowed {
		ok = ok || strings.HasPrefix(url, p)
	}
	if !ok {
		return nil, fmt.Errorf("unexpected download address %q", url)
	}
	cl := &http.Client{Timeout: 5 * time.Minute}
	resp, err := cl.Get(url)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("download: HTTP %d", resp.StatusCode)
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, max+1))
	if err != nil {
		return nil, err
	}
	if int64(len(b)) > max {
		return nil, errors.New("download too big")
	}
	return b, nil
}

// Addon downloads the Simline addon of a release.
func (r *Release) Addon() ([]byte, error) { return r.download("SimlineAddon.zip", 20<<20) }

// download fetches a release file and checks it against its .sha256 file.
func (r *Release) download(name string, max int64) ([]byte, error) {
	url, sumURL := r.Assets[name], r.Assets[name+".sha256"]
	if url == "" || sumURL == "" {
		return nil, fmt.Errorf("%s: %w", name, ErrManual)
	}
	sum, err := fetch(sumURL, 1024)
	if err != nil {
		return nil, err
	}
	want := strings.ToLower(strings.Fields(string(bytes.TrimSpace(sum)) + " x")[0])
	b, err := fetch(url, max)
	if err != nil {
		return nil, err
	}
	got := sha256.Sum256(b)
	if hex.EncodeToString(got[:]) != want {
		return nil, errors.New("checksum does not match – update not installed")
	}
	return b, nil
}
