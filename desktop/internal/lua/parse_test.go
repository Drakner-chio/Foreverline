package lua

import (
	"reflect"
	"testing"
)

const sample = "\xef\xbb\xbf" + `
CraftlineDB = {
	["account"] = "ab12cd34",
	["locale"] = "deDE",
	["chars"] = {
		["Drakner"] = {
			["account"] = "ab12cd34",
			["profs"] = {
				["blacksmithing"] = {
					["rank"] = 150,
					["recipes"] = {
						["i2851"] = true,
					},
				},
			},
		},
	},
	["recipes"] = {
		["i2851"] = {
			["reagents"] = {
				{
					2841, -- [1]
					4, -- [2]
				}, -- [1]
			},
			["name"] = "Bronzene \"Ketten\"handschuhe\\n",
		},
	},
	["items"] = {
		[2880] = { ["v"] = 4.6, ["t"] = 1765100000 },
	},
	["empty"] = {
	},
	["neg"] = -1.5e2,
	["utf"] = "Schmiedekunst \195\164",
}
PacelineCharDB = nil
Other = { "a", "b", nil, }
`

func TestParse(t *testing.T) {
	got, err := ParseSavedVariables([]byte(sample))
	if err != nil {
		t.Fatal(err)
	}
	db := got["CraftlineDB"].(map[string]any)
	if db["account"] != "ab12cd34" {
		t.Fatalf("account: %v", db["account"])
	}
	r := db["recipes"].(map[string]any)["i2851"].(map[string]any)
	if !reflect.DeepEqual(r["reagents"], []any{[]any{2841.0, 4.0}}) {
		t.Fatalf("reagents: %#v", r["reagents"])
	}
	if r["name"] != "Bronzene \"Ketten\"handschuhe\\n" {
		t.Fatalf("name: %q", r["name"])
	}
	if db["items"].(map[string]any)["2880"].(map[string]any)["v"] != 4.6 {
		t.Fatal("items key")
	}
	if db["neg"] != -150.0 {
		t.Fatal("neg")
	}
	if db["utf"] != "Schmiedekunst ä" {
		t.Fatalf("utf: %q", db["utf"])
	}
	if _, ok := got["PacelineCharDB"]; !ok || got["PacelineCharDB"] != nil {
		t.Fatal("nil global")
	}
	if !reflect.DeepEqual(got["Other"], []any{"a", "b"}) {
		t.Fatalf("other: %#v", got["Other"])
	}
}

func TestErrors(t *testing.T) {
	for _, s := range []string{"X = {", "X = \"abc", "= 1", "X = @"} {
		if _, err := ParseSavedVariables([]byte(s)); err == nil {
			t.Errorf("no error for %q", s)
		}
	}
}
