package app

import (
	"errors"
	"log"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/api"
	"github.com/Drakner-chio/Foreverline/desktop/internal/simline"
	"github.com/Drakner-chio/Foreverline/desktop/internal/update"
	"github.com/Drakner-chio/Foreverline/desktop/internal/wow"
)

const (
	simsEvery  = 30 * time.Minute // nothing on its way: somebody may still have used another computer
	addonEvery = time.Hour
)

func newAddon(installed string) (string, []byte, error) {
	r, err := update.CheckSimline(installed)
	if err != nil || r == nil {
		return "", nil, err
	}
	data, err := r.Addon()
	return r.Version, data, err
}

// SimlineMessage is for the settings page.
func (a *App) SimlineMessage() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.simMsg
}

func (a *App) simSay(msg string) {
	a.mu.Lock()
	a.simMsg = msg
	a.mu.Unlock()
}

func (a *App) due(at *time.Time, every time.Duration) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if time.Now().Before(*at) {
		return false
	}
	*at = time.Now().Add(every)
	return true
}

func (a *App) again(at *time.Time) {
	a.mu.Lock()
	*at = time.Time{}
	a.mu.Unlock()
}

// simlineAddon installs or updates the addon, if the player ticked that.
func (a *App) simlineAddon(game string) {
	if !a.Cfg.SimlineAddon {
		return
	}
	dir := wow.AddOnsDir(game)
	have := simline.Installed(dir)
	if a.Running() {
		if have == "" {
			a.simSay("The addon is installed as soon as WoW is closed.")
		}
		return
	}
	if !a.due(&a.addonAt, addonEvery) {
		return
	}
	version, data, err := a.NewAddon(have)
	if err == nil && data != nil {
		if a.Running() { // started during the download
			a.again(&a.addonAt)
			return
		}
		if err = simline.Install(dir, data); err == nil {
			have = version
			log.Printf("Simline addon %s installed", version)
			a.again(&a.simAt)
		}
	}
	switch {
	case err != nil:
		log.Print("Simline addon: ", err)
		if have == "" {
			a.simSay("The addon could not be installed, the app tries again in an hour: " + err.Error())
		}
	case have == "":
		a.simSay("There is no release with the addon yet.")
	default:
		a.simSay("Addon version " + have + " is installed.")
	}
}

// sims brings finished sims into the addon: every round while one is on its way.
func (a *App) sims(cl *api.Client, game string) {
	dir := wow.AddOnsDir(game)
	if cl.Key == "" || !a.Cfg.Enabled("simline") || simline.Installed(dir) == "" || !a.due(&a.simAt, simsEvery) {
		return
	}
	data, err := cl.Sims()
	if errors.Is(err, api.ErrNotLive) {
		return
	}
	if err != nil {
		log.Print("Simline results: ", err)
		a.mu.Lock()
		a.simAt = time.Now().Add(time.Minute)
		a.mu.Unlock()
		return
	}
	online, _ := data["online"].(bool)
	if n, _ := data["pending"].(float64); n > 0 {
		wait := time.Duration(0)
		if !online {
			wait = 2 * time.Minute
		}
		a.mu.Lock()
		a.simAt = time.Now().Add(wait)
		a.mu.Unlock()
	}
	chars, _ := data["chars"].(map[string]any)
	if chars == nil {
		chars = map[string]any{}
	}
	wrote, err := simline.WriteResults(dir, chars)
	if err != nil {
		log.Print("Simline results: ", err)
	} else if wrote {
		log.Printf("Simline results written (%d characters)", len(chars))
	}
}
