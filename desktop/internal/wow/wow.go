// Package wow finds the game folder, its account folders and the files the
// app reads and writes there.
package wow

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Account is one WTF/Account/<NAME> folder.
type Account struct {
	Name string // folder name – stays on the PC
	Dir  string
	Src  string // short hash of the name, sent instead of it
}

// SavedVariables returns the path of an addon's account-wide file.
func (a Account) SavedVariables(file string) string {
	return filepath.Join(a.Dir, "SavedVariables", file)
}

// IsGameDir tells whether dir looks like a WoW game folder (has WTF/Account).
func IsGameDir(dir string) bool {
	st, err := os.Stat(filepath.Join(dir, "WTF", "Account"))
	return err == nil && st.IsDir()
}

// Accounts lists the account folders of a game folder.
func Accounts(gameDir string) ([]Account, error) {
	root := filepath.Join(gameDir, "WTF", "Account")
	entries, err := os.ReadDir(root)
	if err != nil {
		return nil, err
	}
	var out []Account
	for _, e := range entries {
		if !e.IsDir() || strings.EqualFold(e.Name(), "SavedVariables") {
			continue
		}
		dir := filepath.Join(root, e.Name())
		if st, err := os.Stat(filepath.Join(dir, "SavedVariables")); err != nil || !st.IsDir() {
			continue
		}
		sum := sha256.Sum256([]byte(strings.ToUpper(e.Name())))
		out = append(out, Account{Name: e.Name(), Dir: dir, Src: hex.EncodeToString(sum[:])[:12]})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// AddOnsDir is Interface/AddOns of a game folder.
func AddOnsDir(gameDir string) string { return filepath.Join(gameDir, "Interface", "AddOns") }

// Candidates are game folders found in the usual places (best guess first).
func Candidates() []string {
	var roots []string
	for _, drive := range drives() {
		for _, base := range []string{
			`Program Files (x86)\World of Warcraft`, `Program Files\World of Warcraft`,
			`World of Warcraft`, `Games\World of Warcraft`, `Spiele\World of Warcraft`,
			`WoW Forever`, `Games\WoW Forever`, `Program Files\WoW Forever`, `Program Files (x86)\WoW Forever`,
		} {
			roots = append(roots, filepath.Join(drive, base))
		}
	}
	seen := map[string]bool{}
	var out []string
	add := func(d string) {
		if !seen[strings.ToLower(d)] && IsGameDir(d) {
			seen[strings.ToLower(d)] = true
			out = append(out, d)
		}
	}
	for _, r := range roots {
		add(r)
		entries, _ := os.ReadDir(r)
		for _, e := range entries {
			if e.IsDir() {
				add(filepath.Join(r, e.Name())) // _retail_, _classic_era_, _forever_, …
			}
		}
	}
	return out
}
