package update

import (
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestDownloadChecksAndSource(t *testing.T) {
	body := []byte("new app")
	sum := sha256.Sum256(body)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/a.exe":
			w.Write(body)
		case "/a.exe.sha256":
			w.Write([]byte(hex.EncodeToString(sum[:]) + "  a.exe\n"))
		case "/bad.exe.sha256":
			w.Write([]byte("00" + hex.EncodeToString(sum[1:]) + "  bad.exe\n"))
		case "/bad.exe":
			w.Write(body)
		}
	}))
	defer srv.Close()
	old := allowedPrefix
	allowedPrefix = srv.URL + "/"
	defer func() { allowedPrefix = old }()

	r := &Release{Assets: map[string]string{
		"a.exe": srv.URL + "/a.exe", "a.exe.sha256": srv.URL + "/a.exe.sha256",
		"bad.exe": srv.URL + "/bad.exe", "bad.exe.sha256": srv.URL + "/bad.exe.sha256",
		"other.exe": "https://example.com/x", "other.exe.sha256": "https://example.com/x.sha256",
	}}
	if b, err := r.download("a.exe", 1<<20); err != nil || string(b) != "new app" {
		t.Fatalf("good download: %v", err)
	}
	if _, err := r.download("bad.exe", 1<<20); err == nil {
		t.Fatal("a wrong checksum must stop the update")
	}
	if _, err := r.download("other.exe", 1<<20); err == nil {
		t.Fatal("files from elsewhere must not be installed")
	}
	if _, err := r.download("missing.exe", 1<<20); err == nil {
		t.Fatal("missing file")
	}
}
