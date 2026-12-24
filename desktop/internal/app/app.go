// Package app is the heart of the Foreverline app: it watches the addons'
// SavedVariables, uploads the player's own data and writes ForeverlineData.
package app

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"sort"
	"sync"
	"sync/atomic"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/addons"
	"github.com/Drakner-chio/Foreverline/desktop/internal/api"
	"github.com/Drakner-chio/Foreverline/desktop/internal/config"
	"github.com/Drakner-chio/Foreverline/desktop/internal/ingame"
	"github.com/Drakner-chio/Foreverline/desktop/internal/lua"
	"github.com/Drakner-chio/Foreverline/desktop/internal/wow"
)

const (
	tick         = 15 * time.Second
	settle       = 3 * time.Second // a file must be this old before we read it (WoW may still write)
	retryAfter   = 5 * time.Minute
	ingameEvery  = 30 * time.Minute
	notLiveRetry = 6 * time.Hour
)

type State string

const (
	StateOK      State = "ok"
	StateError   State = "error"
	StateKey     State = "key"
	StateNotLive State = "notlive"
	StateOff     State = "off"
	StateMissing State = "missing"
	StateNothing State = "nothing"
)

// Status of one addon file of one account.
type Status struct {
	Account string
	Module  string
	State   State
	Message string
	When    time.Time
}

type fileSeen struct {
	mtime time.Time
	retry time.Time
}

type App struct {
	Cfg     *config.Config
	Version string
	// Running reports whether WoW runs (replaceable in tests).
	Running func() bool
	// Changed is called after every round (e.g. to refresh the tray).
	Changed func()
	// NewAddon looks for a Simline release newer than the installed version (replaceable in tests).
	NewAddon func(installed string) (version string, data []byte, err error)

	mu         sync.Mutex
	status     map[string]*Status
	seen       map[string]fileSeen
	ingameAt   time.Time
	ingameData map[string]any
	ingameMsg  string
	simAt      time.Time // when to ask for sims again
	simMsg     string
	addonAt    time.Time // when to look for a new Simline addon again
	force      chan struct{}
	busy       atomic.Bool // a round (reading files, uploading) is running
	lastErr    string
}

func New(cfg *config.Config, version string) *App {
	return &App{Cfg: cfg, Version: version, Running: wow.Running, NewAddon: newAddon, status: map[string]*Status{},
		seen: map[string]fileSeen{}, force: make(chan struct{}, 1)}
}

// UploadNow makes the next round re-read and re-send everything.
func (a *App) UploadNow() {
	a.mu.Lock()
	a.seen = map[string]fileSeen{}
	a.ingameAt, a.simAt, a.addonAt = time.Time{}, time.Time{}, time.Time{}
	for k := range a.Cfg.Uploaded {
		a.Cfg.SetHash(k, "")
	}
	a.mu.Unlock()
	select {
	case a.force <- struct{}{}:
	default:
	}
}

// Statuses for the UI, sorted.
func (a *App) Statuses() []Status {
	a.mu.Lock()
	defer a.mu.Unlock()
	out := make([]Status, 0, len(a.status))
	for _, s := range a.status {
		out = append(out, *s)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Account != out[j].Account {
			return out[i].Account < out[j].Account
		}
		return out[i].Module < out[j].Module
	})
	return out
}

// Problem is a one-line summary for the tray ("" = all good).
func (a *App) Problem() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.lastErr != "" {
		return a.lastErr
	}
	for _, s := range a.status {
		switch s.State {
		case StateKey:
			return "Upload key missing or not accepted"
		case StateError:
			return s.Module + ": " + s.Message
		}
	}
	return ""
}

func (a *App) InGameMessage() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.ingameMsg
}

func (a *App) set(acc, mod string, st State, msg string) {
	a.mu.Lock()
	a.status[acc+"/"+mod] = &Status{Account: acc, Module: mod, State: st, Message: msg, When: time.Now()}
	a.mu.Unlock()
}

// Run loops until ctx ends.
func (a *App) Run(ctx context.Context) {
	t := time.NewTicker(tick)
	defer t.Stop()
	for {
		a.Round()
		if a.Changed != nil {
			a.Changed()
		}
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		case <-a.force:
		}
	}
}

// GameDir returns the configured game folder, or finds one.
func (a *App) GameDir() string {
	if a.Cfg.GameDir != "" && wow.IsGameDir(a.Cfg.GameDir) {
		return a.Cfg.GameDir
	}
	if c := wow.Candidates(); len(c) > 0 && a.Cfg.GameDir == "" {
		a.Cfg.GameDir = c[0]
		a.Cfg.Save()
		return c[0]
	}
	return ""
}

func (a *App) client() *api.Client {
	return &api.Client{Base: a.Cfg.ServerURL(), Key: a.Cfg.Key(), Version: a.Version}
}

// Round does one pass over all files.
// Busy reports whether a round is running right now (the updater waits for it).
func (a *App) Busy() bool { return a.busy.Load() }

func (a *App) Round() {
	a.busy.Store(true)
	defer a.busy.Store(false)
	game := a.GameDir()
	a.mu.Lock()
	a.lastErr = ""
	a.mu.Unlock()
	if game == "" {
		a.mu.Lock()
		a.lastErr = "WoW folder not found – set it in the settings"
		a.mu.Unlock()
		return
	}
	accounts, err := wow.Accounts(game)
	if err != nil {
		a.mu.Lock()
		a.lastErr = "Cannot read the WTF folder: " + err.Error()
		a.mu.Unlock()
		return
	}
	cl := a.client()
	for _, acc := range accounts {
		for _, m := range addons.All {
			a.file(cl, acc, m)
		}
	}
	a.inGame(cl, game)
	a.simlineAddon(game)
	a.sims(cl, game)
}

func (a *App) file(cl *api.Client, acc wow.Account, m addons.Module) {
	path := acc.SavedVariables(m.File)
	key := acc.Src + "/" + m.ID
	st, err := os.Stat(path)
	if err != nil {
		a.set(acc.Name, m.Name, StateMissing, "not installed or never saved")
		return
	}
	if !a.Cfg.Enabled(m.ID) {
		a.set(acc.Name, m.Name, StateOff, "switched off")
		return
	}
	a.mu.Lock()
	seen := a.seen[path]
	a.mu.Unlock()
	now := time.Now()
	if seen.mtime.Equal(st.ModTime()) && now.Before(seen.retry) {
		return
	}
	if seen.mtime.Equal(st.ModTime()) && seen.retry.IsZero() {
		return
	}
	if now.Sub(st.ModTime()) < settle {
		a.set(acc.Name, m.Name, StateNothing, "waiting until the game has finished saving")
		return
	}
	mark := func(retry time.Duration) {
		s := fileSeen{mtime: st.ModTime()}
		if retry > 0 {
			s.retry = now.Add(retry)
		}
		a.mu.Lock()
		a.seen[path] = s
		a.mu.Unlock()
	}

	payload, err := extract(path, m)
	if errors.Is(err, addons.ErrNothing) {
		a.set(acc.Name, m.Name, StateNothing, "nothing to share yet")
		mark(0)
		return
	}
	if err != nil {
		a.set(acc.Name, m.Name, StateError, err.Error())
		mark(retryAfter)
		return
	}
	payload["src"] = acc.Src
	payload["app"] = a.Version
	body, _ := json.Marshal(payload)
	sum := sha256.Sum256(body)
	hash := hex.EncodeToString(sum[:])
	if a.Cfg.LastHash(key) == hash {
		a.set(acc.Name, m.Name, StateOK, "up to date")
		mark(0)
		return
	}
	res, err := cl.Upload(m.ID, body)
	switch {
	case err == nil:
		a.Cfg.SetHash(key, hash)
		a.Cfg.Save()
		a.set(acc.Name, m.Name, StateOK, summary(res))
		mark(0)
		if m.ID == "simline" {
			a.simAt = time.Time{}
		}
		log.Printf("uploaded %s for %s: %s", m.ID, acc.Src, summary(res))
	case errors.Is(err, api.ErrNotLive):
		a.set(acc.Name, m.Name, StateNotLive, "coming soon on foreverline.de")
		mark(notLiveRetry)
	case errors.Is(err, api.ErrKey):
		a.set(acc.Name, m.Name, StateKey, "upload key missing or not accepted")
		mark(retryAfter)
	case errors.Is(err, api.ErrRejected):
		a.set(acc.Name, m.Name, StateError, err.Error())
		mark(retryAfter * 12)
		log.Printf("%s rejected: %v", m.ID, err)
	default:
		a.set(acc.Name, m.Name, StateError, "server not reachable – will retry")
		mark(retryAfter)
		log.Printf("%s upload failed: %v", m.ID, err)
	}
}

func extract(path string, m addons.Module) (map[string]any, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	globals, err := lua.ParseSavedVariables(data)
	if err != nil {
		return nil, fmt.Errorf("could not read %s: %v", m.File, err)
	}
	db, ok := globals[m.Global].(map[string]any)
	if !ok {
		return nil, addons.ErrNothing
	}
	return m.Extract(db)
}

func summary(res map[string]any) string {
	if res == nil {
		return "uploaded"
	}
	parts := ""
	for _, k := range []string{"chars", "recipes", "votes", "routes", "runs", "drops", "items"} {
		if v, ok := res[k].(float64); ok {
			if parts != "" {
				parts += ", "
			}
			parts += fmt.Sprintf("%d %s", int(v), k)
		}
	}
	if parts == "" {
		return "uploaded"
	}
	return "uploaded: " + parts
}

func (a *App) inGame(cl *api.Client, game string) {
	a.mu.Lock()
	due := time.Since(a.ingameAt) > ingameEvery
	a.mu.Unlock()
	if due && cl.Key != "" {
		data, err := cl.InGame()
		a.mu.Lock()
		a.ingameAt = time.Now()
		switch {
		case err == nil:
			a.ingameData = data
		case errors.Is(err, api.ErrNotLive):
			a.ingameMsg = "nothing to bring into the game yet"
		default:
			a.ingameMsg = "could not fetch: " + err.Error()
		}
		a.mu.Unlock()
	}
	a.mu.Lock()
	data := a.ingameData
	a.mu.Unlock()
	if data == nil {
		return
	}
	if a.Running() {
		a.mu.Lock()
		a.ingameMsg = "waiting until WoW is closed"
		a.mu.Unlock()
		return
	}
	iface, _ := data["interface"].(string)
	wrote, err := ingame.Write(wow.AddOnsDir(game), data, iface)
	a.mu.Lock()
	defer a.mu.Unlock()
	switch {
	case err != nil:
		a.ingameMsg = "could not write ForeverlineData: " + err.Error()
	case wrote:
		a.ingameMsg = "ForeverlineData updated " + time.Now().Format("2006-01-02 15:04")
		log.Print("ForeverlineData written")
	case a.ingameMsg == "" || a.ingameMsg == "waiting until WoW is closed":
		a.ingameMsg = "ForeverlineData up to date"
	}
}
