// Package ingame writes the data addon ForeverlineData that brings data from
// foreverline.de into the game (addons cannot go online themselves).
package ingame

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

const Folder = "ForeverlineData"

// DefaultInterface is the TOC interface number of WoW: Forever 1.60.x.
const DefaultInterface = "16001"

// Lua renders data as `ForeverlineData = { ... }`.
func Lua(data map[string]any, generated time.Time) []byte {
	all := map[string]any{"version": 1.0, "generated": float64(generated.Unix())}
	for k, v := range data {
		if k != "version" && k != "generated" && k != "interface" {
			all[k] = v
		}
	}
	var b bytes.Buffer
	b.WriteString("-- Written by the Foreverline app from foreverline.de – do not edit, it is replaced.\n")
	b.WriteString("ForeverlineData = ")
	write(&b, all, 0)
	b.WriteString("\n")
	return b.Bytes()
}

// Global renders `name = { ... }` for an addon that reads data from foreverline.de itself.
func Global(name string, data map[string]any) []byte {
	var b bytes.Buffer
	b.WriteString("-- Written by the Foreverline app from foreverline.de – do not edit, it is replaced.\n" + name + " = ")
	write(&b, data, 0)
	b.WriteString("\n")
	return b.Bytes()
}

func write(b *bytes.Buffer, v any, depth int) {
	ind := strings.Repeat("\t", depth+1)
	switch t := v.(type) {
	case nil:
		b.WriteString("nil")
	case bool:
		b.WriteString(strconv.FormatBool(t))
	case float64:
		if math.IsNaN(t) || math.IsInf(t, 0) {
			b.WriteString("0")
		} else if t == math.Trunc(t) && math.Abs(t) < 1e15 {
			b.WriteString(strconv.FormatInt(int64(t), 10))
		} else {
			b.WriteString(strconv.FormatFloat(t, 'g', -1, 64))
		}
	case int:
		b.WriteString(strconv.Itoa(t))
	case string:
		b.WriteString(quote(t))
	case []any:
		b.WriteString("{\n")
		for _, e := range t {
			b.WriteString(ind)
			write(b, e, depth+1)
			b.WriteString(",\n")
		}
		b.WriteString(strings.Repeat("\t", depth) + "}")
	case map[string]any:
		keys := make([]string, 0, len(t))
		for k := range t {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		b.WriteString("{\n")
		for _, k := range keys {
			b.WriteString(ind + "[" + quote(k) + "] = ")
			write(b, t[k], depth+1)
			b.WriteString(",\n")
		}
		b.WriteString(strings.Repeat("\t", depth) + "}")
	default:
		b.WriteString(quote(fmt.Sprint(t)))
	}
}

func quote(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for i := 0; i < len(s); i++ {
		c := s[i]
		switch {
		case c == '"' || c == '\\':
			b.WriteByte('\\')
			b.WriteByte(c)
		case c == '\n':
			b.WriteString(`\n`)
		case c == '\r':
			b.WriteString(`\r`)
		case c < 32 || c == 127:
			fmt.Fprintf(&b, `\%03d`, c)
		default:
			b.WriteByte(c)
		}
	}
	b.WriteByte('"')
	return b.String()
}

// TOC of the data addon.
func TOC(iface string) []byte {
	if iface == "" {
		iface = DefaultInterface
	}
	return []byte("## Interface: " + iface + "\n" +
		"## Title: Foreverline Data\n" +
		"## Category: Foreverline\n" +
		"## Notes: Data from foreverline.de, written by the Foreverline app. Do not edit.\n" +
		"## Author: Foreverline\n" +
		"ForeverlineData.lua\n")
}

// Write puts the addon into addonsDir if its content changed. It returns
// whether something was written. The caller must make sure WoW is not running.
func Write(addonsDir string, data map[string]any, iface string) (bool, error) {
	dir := filepath.Join(addonsDir, Folder)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return false, err
	}
	// compare without the timestamp, so unchanged data is not rewritten
	body := Lua(data, time.Unix(0, 0))
	sum := sha256.Sum256(append(body, TOC(iface)...))
	hash := hex.EncodeToString(sum[:])
	marker := filepath.Join(dir, ".hash")
	if old, err := os.ReadFile(marker); err == nil && string(old) == hash {
		return false, nil
	}
	if err := AtomicWrite(filepath.Join(dir, Folder+".toc"), TOC(iface)); err != nil {
		return false, err
	}
	if err := AtomicWrite(filepath.Join(dir, "ForeverlineData.lua"), Lua(data, time.Now())); err != nil {
		return false, err
	}
	return true, os.WriteFile(marker, []byte(hash), 0o644)
}

// AtomicWrite replaces a file in one step, so the game never reads half of it.
func AtomicWrite(path string, data []byte) error {
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
