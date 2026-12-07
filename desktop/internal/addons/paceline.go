package addons

// Paceline uploads the player's own, non-private, non-imported runs – and
// nothing if the player switched sharing off (an empty list removes earlier
// uploads from the site).
func Paceline(db map[string]any) (map[string]any, error) {
	account := str(db["account"])
	if account == "" {
		return nil, ErrNothing
	}
	out := map[string]any{"account": account, "runs": map[string]any{}}
	copyIf(out, db, "format", "locale", "addonVersion")
	if v, ok := db["share"].(bool); ok && !v {
		out["share"] = false
		return out, nil
	}
	runs := map[string]any{}
	for id, r := range mapOf(db["runs"]) {
		rm := mapOf(r)
		if rm == nil || str(rm["account"]) != account || truthy(rm["imported"]) || truthy(rm["private"]) {
			continue
		}
		runs[id] = rm
	}
	out["runs"] = runs
	return out, nil
}
