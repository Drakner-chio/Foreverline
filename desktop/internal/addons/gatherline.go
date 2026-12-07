package addons

// Gatherline uploads exactly the routes the player marked "Share on
// Foreverline" (GatherlineDB.foreverline). No table = no shared routes, which
// removes earlier ones from the site.
func Gatherline(db map[string]any) (map[string]any, error) {
	fl := mapOf(db["foreverline"])
	out := map[string]any{"format": 1.0, "routes": map[string]any{}}
	if fl == nil {
		return out, nil
	}
	copyIf(out, fl, "format", "version", "locale")
	routes := map[string]any{}
	for uid, r := range mapOf(fl["routes"]) {
		rm := mapOf(r)
		if rm == nil {
			continue
		}
		clean := map[string]any{}
		copyIf(clean, rm, "uid", "code", "name", "map", "zone", "kinds", "nodes", "length", "walked", "own", "updated")
		routes[uid] = clean
	}
	out["routes"] = routes
	return out, nil
}
