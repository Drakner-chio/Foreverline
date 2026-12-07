package ingame

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/Drakner-chio/Foreverline/desktop/internal/lua"
)

func TestRoundTrip(t *testing.T) {
	data := map[string]any{"paceline": map[string]any{"ghosts": []any{
		map[string]any{"run": "PCL1^Drakner^^WARRIOR^1^10^3600^5000", "board": "Durotar \"1-10\"", "rank": 1.0, "player": "Ä\nB"},
		"PCL1^x",
	}}}
	src := Lua(data, time.Unix(1765000000, 0))
	g, err := lua.ParseSavedVariables(src)
	if err != nil {
		t.Fatalf("%v\n%s", err, src)
	}
	fd := g["ForeverlineData"].(map[string]any)
	if fd["version"] != 1.0 || fd["generated"] != 1765000000.0 {
		t.Fatalf("header: %v", fd)
	}
	ghosts := fd["paceline"].(map[string]any)["ghosts"].([]any)
	if ghosts[0].(map[string]any)["board"] != "Durotar \"1-10\"" || ghosts[0].(map[string]any)["player"] != "Ä\nB" || ghosts[1] != "PCL1^x" {
		t.Fatalf("ghosts: %v", ghosts)
	}
}

func TestWriteOnlyOnChange(t *testing.T) {
	dir := t.TempDir()
	data := map[string]any{"paceline": map[string]any{"ghosts": []any{"a"}}}
	if w, err := Write(dir, data, ""); err != nil || !w {
		t.Fatal("first write")
	}
	if w, _ := Write(dir, data, ""); w {
		t.Fatal("unchanged data rewritten")
	}
	toc, _ := os.ReadFile(filepath.Join(dir, Folder, Folder+".toc"))
	if len(toc) == 0 {
		t.Fatal("no toc")
	}
	data["paceline"] = map[string]any{"ghosts": []any{"b"}}
	if w, _ := Write(dir, data, ""); !w {
		t.Fatal("changed data not written")
	}
}
