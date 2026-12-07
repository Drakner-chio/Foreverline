package wow

import (
	"os"
	"path/filepath"
	"testing"
)

func TestAccounts(t *testing.T) {
	game := t.TempDir()
	for _, d := range []string{"WTF/Account/ALEX#1/SavedVariables", "WTF/Account/SavedVariables", "WTF/Account/EMPTY"} {
		os.MkdirAll(filepath.Join(game, d), 0o755)
	}
	if !IsGameDir(game) {
		t.Fatal("game dir not recognised")
	}
	acc, err := Accounts(game)
	if err != nil || len(acc) != 1 || acc[0].Name != "ALEX#1" || len(acc[0].Src) != 12 {
		t.Fatalf("accounts: %v %v", acc, err)
	}
}
