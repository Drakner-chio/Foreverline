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
	itemOut := map[string]any{}
	for id, it := range mapOf(db["items"]) {
		if items[id] {
			itemOut[id] = it
		}
	}
	out := map[string]any{"account": account, "chars": chars, "recipes": recipes, "items": itemOut}
	copyIf(out, db, "locale")
	return out, nil
}

func itemKey(f float64) string {
	if f == math.Trunc(f) {
		return strconv.FormatInt(int64(f), 10)
	}
	return fmt.Sprint(f)
}
