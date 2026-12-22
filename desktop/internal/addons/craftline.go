package addons

import (
	"fmt"
	"math"
	"strconv"
)

// Craftline keeps the player's own characters (chars[*].account == account),
// the recipe definitions they use and the item names/prices of those recipes.
func Craftline(db map[string]any) (map[string]any, error) {
	account := str(db["account"])
	if account == "" {
		return nil, ErrNothing
	}
	chars := map[string]any{}
	used := map[string]bool{}
	for name, c := range mapOf(db["chars"]) {
		cm := mapOf(c)
		if cm == nil || str(cm["account"]) != account {
			continue // someone else's character, learned in a group
		}
		chars[name] = cm
		for _, p := range mapOf(cm["profs"]) {
			for key, on := range mapOf(mapOf(p)["recipes"]) {
				if truthy(on) {
					used[key] = true
				}
			}
		}
	}
	if len(chars) == 0 {
		return nil, ErrNothing
	}
	recipes := map[string]any{}
	items := map[string]bool{}
	for key, r := range mapOf(db["recipes"]) {
		rm := mapOf(r)
		if !used[key] || rm == nil {
			continue
		}
		recipes[key] = rm
		if id, ok := rm["item"].(float64); ok {
			items[itemKey(id)] = true
		}
		for _, pair := range listOf(rm["reagents"]) {
			if l := listOf(pair); len(l) > 0 {
				if id, ok := l[0].(float64); ok {
					items[itemKey(id)] = true
				}
			}
		}
	}
	// Collection lists: only the headers and lines this account changed last,
	// and how many of the listed items its own characters have.
	lists := map[string]any{}
	for id, l := range mapOf(db["lists"]) {
		lm := mapOf(l)
		if lm == nil {
			continue
		}
		out := map[string]any{}
		if str(lm["by"]) == account {
			for _, k := range []string{"name", "note", "by", "created", "u", "del", "per"} {
				if v, ok := lm[k]; ok {
					out[k] = v
				}
			}
		}
		// "takes part" tick of a per-player list: only this account's own
		if m := mapOf(mapOf(lm["members"])[account]); m != nil {
			out["members"] = map[string]any{account: m}
		}
		entries := map[string]any{}
		for item, e := range mapOf(lm["entries"]) {
			em := mapOf(e)
			if em == nil {
				continue
			}
			items[item] = true // name and price of every listed item (game data, not personal)
			if str(em["by"]) == account {
				entries[item] = em
			}
		}
		if len(entries) > 0 {
			out["entries"] = entries
		}
		if len(out) > 0 {
			lists[id] = out
		}
	}
	haves := map[string]any{}
	if h := mapOf(mapOf(db["haves"])[account]); h != nil {
		haves[account] = h
	}

	// Profession cooldowns (Craftline 0.3.8): only this account's characters, without the local "told".
	cds := map[string]any{}
	for name, c := range mapOf(db["cds"]) {
		cm := mapOf(c)
		if cm == nil || str(cm["acc"]) != account {
			continue // learned from the group
		}
		e := map[string]any{}
		for key, v := range mapOf(cm["e"]) {
			vm := mapOf(v)
			if vm == nil {
				continue
			}
			o := map[string]any{}
			for _, k := range []string{"r", "d", "prof", "n", "rk"} {
				if x, ok := vm[k]; ok {
					o[k] = x
				}
			}
			e[key] = o
		}
		if len(e) > 0 {
			cds[name] = map[string]any{"u": cm["u"], "e": e}
		}
	}

	itemOut := map[string]any{}
	for id, it := range mapOf(db["items"]) {
		if items[id] {
			itemOut[id] = it
		}
	}
	out := map[string]any{"account": account, "chars": chars, "recipes": recipes, "items": itemOut}
	if len(lists) > 0 {
		out["lists"] = lists
	}
	if len(haves) > 0 {
		out["haves"] = haves
	}
	if len(cds) > 0 {
		out["cds"] = cds
	}
	copyIf(out, db, "locale")
	return out, nil
}

func itemKey(f float64) string {
	if f == math.Trunc(f) {
		return strconv.FormatInt(int64(f), 10)
	}
	return fmt.Sprint(f)
}
