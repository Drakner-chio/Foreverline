// Package addons turns an addon's SavedVariables into what may leave the PC:
// only the player's own data, never what the addon learned about others.
package addons

import (
	"errors"
	"sort"
)

// ErrNothing means there is nothing to upload from this file (yet).
var ErrNothing = errors.New("nothing to upload")

// Module describes one addon.
type Module struct {
	ID      string // used in the API path: /api/<ID>/upload
	Name    string // shown in the app
	File    string // SavedVariables file name
	Global  string // the table the addon saves
	Extract func(db map[string]any) (map[string]any, error)
}

// All modules in display order.
var All = []Module{
	{ID: "craftline", Name: "Craftline", File: "Craftline.lua", Global: "CraftlineDB", Extract: Craftline},
	{ID: "gatherline", Name: "Gatherline", File: "Gatherline.lua", Global: "GatherlineDB", Extract: Gatherline},
	{ID: "gearshare", Name: "GearShare", File: "GearShare.lua", Global: "GearShareDB", Extract: GearShare},
	{ID: "heatline", Name: "Heatline", File: "Heatline.lua", Global: "HeatlineDB", Extract: Heatline},
	{ID: "namescore", Name: "NameScore", File: "NameScore.lua", Global: "NameScoreDB", Extract: NameScore},
	{ID: "paceline", Name: "Paceline", File: "Paceline.lua", Global: "PacelineDB", Extract: Paceline},
	{ID: "simline", Name: "Simline", File: "Simline.lua", Global: "SimlineDB", Extract: Simline},
}

// ByID finds a module.
func ByID(id string) (Module, bool) {
	for _, m := range All {
		if m.ID == id {
			return m, true
		}
	}
	return Module{}, false
}

func mapOf(v any) map[string]any {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	if l, ok := v.([]any); ok && len(l) == 0 {
		return map[string]any{}
	}
	return nil
}

func listOf(v any) []any {
	switch t := v.(type) {
	case []any:
		return t
	case map[string]any: // a sparse array – keep the values in key order
		keys := make([]string, 0, len(t))
		for k := range t {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		out := make([]any, 0, len(keys))
		for _, k := range keys {
			out = append(out, t[k])
		}
		return out
	}
	return nil
}

func str(v any) string {
	s, _ := v.(string)
	return s
}

func truthy(v any) bool {
	switch t := v.(type) {
	case nil:
		return false
	case bool:
		return t
	}
	return true
}

func copyIf(dst, src map[string]any, keys ...string) {
	for _, k := range keys {
		if v, ok := src[k]; ok && v != nil {
			dst[k] = v
		}
	}
}
