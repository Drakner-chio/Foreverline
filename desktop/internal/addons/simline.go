package addons

import "strings"

// Simline uploads what each of the player's characters wears and carries, as the
// text the addon wrote, without its time stamp (the same gear is the same upload).
// Characters with "/simline share off" are left out and disappear on the site.
func Simline(db map[string]any) (map[string]any, error) {
	export, chars := mapOf(db["export"]), mapOf(db["chars"])
	out := map[string]any{}
	for key, v := range export {
		text := str(v)
		if !strings.HasPrefix(text, "SIMLINE1;") {
			continue
		}
		if share, set := mapOf(chars[key])["share"].(bool); set && !share {
			continue
		}
		var keep []string
		for _, part := range strings.Split(text, ";") {
			if !strings.HasPrefix(part, "t=") {
				keep = append(keep, part)
			}
		}
		out[key] = strings.Join(keep, ";")
	}
	if len(export) == 0 {
		return nil, ErrNothing
	}
	return map[string]any{"chars": out}, nil
}
