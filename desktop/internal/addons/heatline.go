package addons

// Heatline exports what each character shares into HeatlineDB.foreverline at
// logout; Heatline only ever records the player's own characters. Characters the
// player stopped sharing are no longer in the table, so they disappear on the site.
func Heatline(db map[string]any) (map[string]any, error) {
	fl := mapOf(db["foreverline"])
	if fl == nil || str(fl["account"]) == "" {
		return nil, ErrNothing
	}
	out := map[string]any{"chars": map[string]any{}}
	copyIf(out, fl, "format", "account", "locale", "addonVersion")
	if chars := mapOf(fl["chars"]); chars != nil {
		out["chars"] = chars
	}
	return out, nil
}
