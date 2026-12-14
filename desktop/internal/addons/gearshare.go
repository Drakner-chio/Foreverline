package addons

// GearShare writes what may be shared into GearShareDB.foreverline: anonymous
// drop observations and the wish lists of the player's own characters (each
// switchable in the game), and – with drops – where the game's dungeon journal
// says items drop (game data). No table = nothing shared, which removes earlier
// wish lists from the site.
func GearShare(db map[string]any) (map[string]any, error) {
	fl := mapOf(db["foreverline"])
	out := map[string]any{"format": 1.0, "drops": map[string]any{}, "wishlists": map[string]any{}}
	if fl == nil {
		return out, nil
	}
	copyIf(out, fl, "format", "version", "locale", "drops", "journal", "wishlists")
	return out, nil
}
