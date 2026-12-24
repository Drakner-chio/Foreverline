// Package update looks for a newer app release on GitHub.
package update

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"
)

const (
	releases        = "https://api.github.com/repos/Drakner-chio/Foreverline/releases?per_page=30"
	simlineReleases = "https://api.github.com/repos/Drakner-chio/Simline/releases?per_page=10"
)

type Release struct {
	Version string
	URL     string
	Assets  map[string]string // file name -> download URL
}

// Check returns the newest release tagged app-v*, if it is newer than current.
func Check(current string) (*Release, error) { return newest(releases, "app-v", "", current) }

// CheckSimline returns the newest Simline release with the addon in it, if it is newer than current ("" = not installed).
func CheckSimline(current string) (*Release, error) {
	return newest(simlineReleases, "v", "SimlineAddon.zip", current)
}

func newest(from, prefix, asset, current string) (*Release, error) {
	cl := &http.Client{Timeout: 20 * time.Second}
	req, _ := http.NewRequest("GET", from, nil)
	req.Header.Set("Accept", "application/vnd.github+json")
	resp, err := cl.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("GitHub: HTTP %d", resp.StatusCode)
	}
	var list []struct {
		Tag        string `json:"tag_name"`
		URL        string `json:"html_url"`
		Draft      bool   `json:"draft"`
		Prerelease bool   `json:"prerelease"`
		Assets     []struct {
			Name string `json:"name"`
			URL  string `json:"browser_download_url"`
		} `json:"assets"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&list); err != nil {
		return nil, err
	}
	var best *Release
	for _, r := range list {
		if r.Draft || r.Prerelease || !strings.HasPrefix(r.Tag, prefix) {
			continue
		}
		v := strings.TrimPrefix(r.Tag, prefix)
		has := asset == ""
		for _, a := range r.Assets {
			has = has || a.Name == asset
		}
		if has && Newer(v, current) && (best == nil || Newer(v, best.Version)) {
			best = &Release{Version: v, URL: r.URL, Assets: map[string]string{}}
			for _, a := range r.Assets {
				best.Assets[a.Name] = a.URL
			}
		}
	}
	return best, nil
}

// Newer compares dotted versions ("1.2.10" > "1.2.9"); anything is newer than "dev".
func Newer(a, b string) bool {
	if b == "" || b == "dev" {
		return a != "" && a != "dev"
	}
	pa, pb := strings.Split(a, "."), strings.Split(b, ".")
	for i := 0; i < len(pa) || i < len(pb); i++ {
		var x, y int
		if i < len(pa) {
			x, _ = strconv.Atoi(strings.SplitN(pa[i], "-", 2)[0])
		}
		if i < len(pb) {
			y, _ = strconv.Atoi(strings.SplitN(pb[i], "-", 2)[0])
		}
		if x != y {
			return x > y
		}
	}
	return false
}
