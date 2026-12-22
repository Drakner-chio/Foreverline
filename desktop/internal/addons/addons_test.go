package addons

import (
	"testing"

	"github.com/Drakner-chio/Foreverline/desktop/internal/lua"
)

func parse(t *testing.T, src, global string) map[string]any {
	t.Helper()
	g, err := lua.ParseSavedVariables([]byte(src))
	if err != nil {
		t.Fatal(err)
	}
	return g[global].(map[string]any)
}

func TestCraftlineOnlyOwn(t *testing.T) {
	db := parse(t, `CraftlineDB = {
	["account"] = "me000001", ["locale"] = "deDE",
	["chars"] = {
		["Drakner"] = { ["account"] = "me000001", ["profs"] = { ["mining"] = { ["recipes"] = { ["i2841"] = true } } } },
		["Fremder"] = { ["account"] = "other001", ["profs"] = { ["tailoring"] = { ["recipes"] = { ["i2580"] = true } } } },
	},
	["recipes"] = {
		["i2841"] = { ["item"] = 2841, ["reagents"] = { { 2770, 1 }, { 2771, 1 } } },
		["i2580"] = { ["item"] = 2580, ["reagents"] = { { 2589, 1 } } },
	},
	["items"] = { [2841] = { ["n"] = "Bronze" }, [2770] = { ["ah"] = 45 }, [2589] = { ["ah"] = 10 } },
	["accounts"] = { ["other001"] = { ["name"] = "Fremder" } },
}`, "CraftlineDB")
	out, err := Craftline(db)
	if err != nil {
		t.Fatal(err)
	}
	chars := out["chars"].(map[string]any)
	if len(chars) != 1 || chars["Drakner"] == nil {
		t.Fatalf("chars: %v", chars)
	}
	if _, ok := out["recipes"].(map[string]any)["i2580"]; ok {
		t.Fatal("foreign recipe uploaded")
	}
	items := out["items"].(map[string]any)
	if items["2589"] != nil || items["2841"] == nil || items["2770"] == nil {
		t.Fatalf("items: %v", items)
	}
	if _, ok := out["accounts"]; ok {
		t.Fatal("accounts must not be uploaded")
	}
}

func TestNameScoreOnlyOwnVotes(t *testing.T) {
	db := parse(t, `NameScoreDB = {
	["chars"] = { ["Drakner-Axt"] = { ["f"] = "H" } },
	["votes"] = {
		["Pfeil-Bogen"] = {
			["Drakner-Axt"] = { ["s"] = 8, ["tags"] = { ["lustig"] = true, ["episch"] = true }, ["ts"] = 1765000000 },
			["Jemand-Anders"] = { ["s"] = 2, ["ts"] = 1765000000 },
		},
		["G:Legenden der Horde"] = { ["Drakner-Axt"] = { ["s"] = 0, ["ts"] = 1765000100 } },
	},
	["rated"] = { ["Drakner-Axt"] = { ["Pfeil-Bogen"] = true, ["X-Y"] = true }, ["Jemand-Anders"] = { ["A-B"] = true } },
	["judges"] = { ["Jemand-Anders"] = 99 },
	["optout"] = { ["Jemand-Anders"] = true },
	["links"] = { ["code"] = "secret" },
	["settings"] = { ["optOut"] = false, ["showInJudges"] = false },
}`, "NameScoreDB")
	out, err := NameScore(db)
	if err != nil {
		t.Fatal(err)
	}
	votes := out["votes"].([]any)
	if len(votes) != 2 {
		t.Fatalf("votes: %v", votes)
	}
	for _, v := range votes {
		if v.(map[string]any)["voter"] != "Drakner-Axt" {
			t.Fatal("foreign vote uploaded")
		}
	}
	first := votes[1].(map[string]any)
	if tags := first["tags"].([]string); len(tags) != 2 || tags[0] != "episch" {
		t.Fatalf("tags: %v", first)
	}
	if out["judges"].(map[string]any)["Drakner-Axt"] != 2 || out["showInJudges"] != false {
		t.Fatalf("judges/settings: %v", out)
	}
	for _, k := range []string{"optout", "links", "rated"} {
		if _, ok := out[k]; ok {
			t.Fatalf("%s must not be uploaded", k)
		}
	}
}

func TestGatherline(t *testing.T) {
	out, _ := Gatherline(map[string]any{})
	if len(out["routes"].(map[string]any)) != 0 {
		t.Fatal("no table = no routes")
	}
	db := parse(t, `GatherlineDB = { ["routes"] = { ["mine"] = {} }, ["foreverline"] = { ["format"] = 1, ["locale"] = "deDE",
	["routes"] = { ["a1b2c3d4e5f6"] = { ["uid"] = "a1b2c3d4e5f6", ["code"] = "GL1^x", ["map"] = 2548, ["kinds"] = { "Iron Deposit" }, ["secret"] = 1 } } } }`, "GatherlineDB")
	out, _ = Gatherline(db)
	r := out["routes"].(map[string]any)["a1b2c3d4e5f6"].(map[string]any)
	if r["code"] != "GL1^x" || r["secret"] != nil {
		t.Fatalf("route: %v", r)
	}
}

func TestPaceline(t *testing.T) {
	db := parse(t, `PacelineDB = { ["account"] = "me000001", ["format"] = 1, ["runs"] = {
		["A"] = { ["account"] = "me000001", ["char"] = "Drakner" },
		["B"] = { ["account"] = "me000001", ["private"] = true },
		["C"] = { ["account"] = "me000001", ["imported"] = "foreverline" },
		["D"] = { ["account"] = "friend01" },
	} }`, "PacelineDB")
	out, _ := Paceline(db)
	runs := out["runs"].(map[string]any)
	if len(runs) != 1 || runs["A"] == nil {
		t.Fatalf("runs: %v", runs)
	}
	db["share"] = false
	out, _ = Paceline(db)
	if len(out["runs"].(map[string]any)) != 0 {
		t.Fatal("share=false must upload nothing")
	}
}

func TestHeatlineAndGearShare(t *testing.T) {
	if _, err := Heatline(map[string]any{}); err != ErrNothing {
		t.Fatal("no table must mean nothing")
	}
	db := parse(t, `HeatlineDB = { ["settings"] = {}, ["foreverline"] = { ["format"] = 1, ["account"] = "4o226hm1",
		["chars"] = { ["Tank-Forever"] = { ["name"] = "Tank", ["maps"] = { { ["cells"] = "5,1.3" } } } } } }`, "HeatlineDB")
	out, err := Heatline(db)
	if err != nil || out["account"] != "4o226hm1" || out["chars"].(map[string]any)["Tank-Forever"] == nil {
		t.Fatalf("heatline: %v %v", out, err)
	}
	if _, ok := out["settings"]; ok {
		t.Fatal("settings must not be uploaded")
	}
	out, _ = GearShare(map[string]any{"wishes": 1})
	if len(out["wishlists"].(map[string]any)) != 0 {
		t.Fatal("no table = empty wish lists")
	}
	db = parse(t, `GearShareDB = { ["foreverline"] = { ["format"] = 1, ["locale"] = "deDE",
		["drops"] = { [7719] = { ["iid"] = 189, ["n"] = 3 } }, ["wishlists"] = { ["A-B"] = { ["name"] = "A" } } } }`, "GearShareDB")
	out, _ = GearShare(db)
	if out["drops"].(map[string]any)["7719"] == nil || out["wishlists"].(map[string]any)["A-B"] == nil {
		t.Fatalf("gearshare: %v", out)
	}
}

func TestCraftlineListsOnlyOwnLines(t *testing.T) {
	db := parse(t, `CraftlineDB = {
	["account"] = "me000001",
	["chars"] = { ["Drakner"] = { ["account"] = "me000001", ["profs"] = {} } },
	["items"] = { [12360] = { ["n"] = "Arkanit" }, [14047] = { ["n"] = "Runenstoff" } },
	["lists"] = {
		["me000001-L1"] = { ["id"] = "me000001-L1", ["name"] = "T0.5", ["by"] = "me000001", ["u"] = 5,
			["entries"] = { [12360] = { ["qty"] = 20, ["by"] = "me000001", ["u"] = 5 },
			                [14047] = { ["qty"] = 40, ["by"] = "other001", ["u"] = 6, ["note"] = "theirs" } } },
		["other001-L1"] = { ["id"] = "other001-L1", ["name"] = "Theirs", ["by"] = "other001", ["u"] = 3, ["entries"] = {} },
		["I-t05"] = { ["id"] = "I-t05", ["name"] = "T0.5", ["by"] = "other001", ["u"] = 3, ["per"] = "player",
			["members"] = { ["me000001"] = { ["on"] = true, ["u"] = 4, ["by"] = "me000001" }, ["other001"] = { ["on"] = true, ["u"] = 4 } },
			["entries"] = {} },
	},
	["haves"] = { ["me000001"] = { ["u"] = 7, ["n"] = { [12360] = 3 } }, ["other001"] = { ["u"] = 7, ["n"] = { [14047] = 9 } } },
	["bags"] = { ["Drakner"] = { [12360] = 3 } },
}`, "CraftlineDB")
	out, err := Craftline(db)
	if err != nil {
		t.Fatal(err)
	}
	lists := out["lists"].(map[string]any)
	if len(lists) != 2 {
		t.Fatalf("lists: %v", lists)
	}
	members := lists["I-t05"].(map[string]any)["members"].(map[string]any)
	if len(members) != 1 || members["me000001"] == nil || lists["I-t05"].(map[string]any)["name"] != nil {
		t.Fatalf("per-player list: only my own tick, no header: %v", lists["I-t05"])
	}
	l := lists["me000001-L1"].(map[string]any)
	entries := l["entries"].(map[string]any)
	if len(entries) != 1 || entries["12360"] == nil || l["name"] != "T0.5" {
		t.Fatalf("list: %v", l)
	}
	haves := out["haves"].(map[string]any)
	if len(haves) != 1 || haves["me000001"] == nil {
		t.Fatalf("haves: %v", haves)
	}
	if out["items"].(map[string]any)["14047"] == nil {
		t.Fatal("names of listed items should come along")
	}
	if _, ok := out["bags"]; ok {
		t.Fatal("bags per character must not be uploaded")
	}
}

func TestCraftlineCooldownsOnlyOwn(t *testing.T) {
	db := parse(t, `CraftlineDB = {
	["account"] = "me000001",
	["chars"] = { ["Drakner"] = { ["account"] = "me000001", ["profs"] = {} } },
	["cds"] = {
		["Drakner-Forever"] = { ["acc"] = "me000001", ["u"] = 5, ["e"] = {
			["s17187"] = { ["r"] = 1766572800, ["d"] = 172800, ["prof"] = "alchemy", ["n"] = "Transmutieren: Arkanit",
			               ["rk"] = "i12360", ["told"] = 1766572800 } } },
		["Fremder-Forever"] = { ["acc"] = "other001", ["u"] = 9, ["e"] = { ["i15846"] = { ["r"] = 1 } } },
	},
}`, "CraftlineDB")
	out, err := Craftline(db)
	if err != nil {
		t.Fatal(err)
	}
	cds := out["cds"].(map[string]any)
	if len(cds) != 1 || cds["Drakner-Forever"] == nil {
		t.Fatalf("cds: %v", cds)
	}
	e := cds["Drakner-Forever"].(map[string]any)["e"].(map[string]any)["s17187"].(map[string]any)
	if _, ok := e["told"]; ok || e["r"] == nil || e["n"] == nil {
		t.Fatalf("entry: %v", e)
	}
}
