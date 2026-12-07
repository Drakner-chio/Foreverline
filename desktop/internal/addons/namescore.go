package addons

import "sort"

// NameScore keeps the own characters (chars), only the votes those characters
// cast, how many names each of them has rated (the count, not the list) and the
// player's own privacy settings. Other people's votes, judges, opt-outs and
// links never leave the PC.
func NameScore(db map[string]any) (map[string]any, error) {
	chars := map[string]any{}
	for name, c := range mapOf(db["chars"]) {
		entry := map[string]any{}
		if cm := mapOf(c); cm != nil {
			copyIf(entry, cm, "f")
		}
		chars[name] = entry
	}
	if len(chars) == 0 {
		return nil, ErrNothing
	}
	votes := []any{}
	for key, byVoter := range mapOf(db["votes"]) {
		for voter, v := range mapOf(byVoter) {
			if _, own := chars[voter]; !own {
				continue
			}
			vm := mapOf(v)
			if vm == nil {
				continue
			}
			tags := []string{}
			for tag, on := range mapOf(vm["tags"]) {
				if truthy(on) {
					tags = append(tags, tag)
				}
			}
			for _, tag := range listOf(vm["tags"]) { // tags saved as a list
				if s := str(tag); s != "" {
					tags = append(tags, s)
				}
			}
			sort.Strings(tags)
			votes = append(votes, map[string]any{"key": key, "voter": voter, "s": vm["s"], "tags": tags, "ts": vm["ts"]})
		}
	}
	sort.Slice(votes, func(i, j int) bool {
		a, b := votes[i].(map[string]any), votes[j].(map[string]any)
		if a["key"] != b["key"] {
			return a["key"].(string) < b["key"].(string)
		}
		return a["voter"].(string) < b["voter"].(string)
	})
	judges := map[string]any{}
	rated := mapOf(db["rated"])
	for name := range chars {
		judges[name] = len(mapOf(rated[name]))
	}
	settings := mapOf(db["settings"])
	showInJudges := true
	if v, ok := settings["showInJudges"].(bool); ok {
		showInJudges = v
	}
	out := map[string]any{
		"chars": chars, "votes": votes, "judges": judges,
		"optOut": truthy(settings["optOut"]), "showInJudges": showInJudges,
	}
	copyIf(out, db, "optOutTs", "version", "locale")
	return out, nil
}
