// Package lua reads WoW SavedVariables files: tables, strings, numbers,
// booleans, nil and comments – the subset WoW writes. Values come back in
// JSON shape: tables become map[string]any (keys as text) or []any when they
// are plain arrays; numbers are float64.
package lua

import (
	"bytes"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
)

type parser struct {
	s []byte
	i int
}

// Error carries the byte offset of a parse problem.
type Error struct {
	Pos int
	Msg string
}

func (e *Error) Error() string { return fmt.Sprintf("lua: %s at byte %d", e.Msg, e.Pos) }

func (p *parser) fail(msg string) error { return &Error{p.i, msg} }

func (p *parser) ws() {
	for p.i < len(p.s) {
		c := p.s[p.i]
		switch {
		case c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == ',' || c == ';':
			p.i++
		case bytes.HasPrefix(p.s[p.i:], []byte("--[[")):
			end := bytes.Index(p.s[p.i:], []byte("]]"))
			if end < 0 {
				p.i = len(p.s)
			} else {
				p.i += end + 2
			}
		case bytes.HasPrefix(p.s[p.i:], []byte("--")):
			end := bytes.IndexByte(p.s[p.i:], '\n')
			if end < 0 {
				p.i = len(p.s)
			} else {
				p.i += end + 1
			}
		default:
			return
		}
	}
}

func (p *parser) peek() byte {
	p.ws()
	if p.i < len(p.s) {
		return p.s[p.i]
	}
	return 0
}

func (p *parser) expect(c byte) error {
	if p.peek() != c {
		return p.fail(fmt.Sprintf("expected %q", c))
	}
	p.i++
	return nil
}

func isNameStart(c byte) bool { return c == '_' || (c|0x20 >= 'a' && c|0x20 <= 'z') }
func isNameChar(c byte) bool  { return isNameStart(c) || (c >= '0' && c <= '9') }

func (p *parser) name() string {
	if p.i >= len(p.s) || !isNameStart(p.s[p.i]) {
		return ""
	}
	j := p.i
	for j < len(p.s) && isNameChar(p.s[j]) {
		j++
	}
	return string(p.s[p.i:j])
}

func (p *parser) str() (string, error) {
	q := p.s[p.i]
	p.i++
	var out []byte
	for {
		if p.i >= len(p.s) {
			return "", p.fail("unterminated string")
		}
		c := p.s[p.i]
		if c == q {
			p.i++
			return string(out), nil
		}
		if c != '\\' {
			out = append(out, c)
			p.i++
			continue
		}
		p.i++
		if p.i >= len(p.s) {
			return "", p.fail("unterminated string")
		}
		e := p.s[p.i]
		if e >= '0' && e <= '9' { // \ddd is one byte
			j, n := p.i, 0
			for j < len(p.s) && j < p.i+3 && p.s[j] >= '0' && p.s[j] <= '9' {
				n = n*10 + int(p.s[j]-'0')
				j++
			}
			if n > 255 {
				return "", p.fail("bad escape")
			}
			out = append(out, byte(n))
			p.i = j
			continue
		}
		switch e {
		case 'n', '\n':
			out = append(out, '\n')
		case 't':
			out = append(out, '\t')
		case 'r':
			out = append(out, '\r')
		case 'a':
			out = append(out, '\a')
		case 'b':
			out = append(out, '\b')
		case 'f':
			out = append(out, '\f')
		case 'v':
			out = append(out, '\v')
		default:
			out = append(out, e)
		}
		p.i++
	}
}

func (p *parser) number() (float64, bool) {
	j := p.i
	if j < len(p.s) && p.s[j] == '-' {
		j++
	}
	rest := strings.ToLower(string(p.s[j:min(len(p.s), j+3)]))
	if rest == "inf" || rest == "nan" {
		neg := p.s[p.i] == '-'
		p.i = j + 3
		if rest == "nan" {
			return math.NaN(), true
		}
		if neg {
			return math.Inf(-1), true
		}
		return math.Inf(1), true
	}
	for j < len(p.s) && strings.IndexByte("0123456789.eExX+-abcdefABCDEF", p.s[j]) >= 0 {
		if (p.s[j] == '+' || p.s[j] == '-') && !(p.s[j-1] == 'e' || p.s[j-1] == 'E') {
			break
		}
		j++
	}
	txt := string(p.s[p.i:j])
	var f float64
	var err error
	if strings.HasPrefix(strings.TrimPrefix(txt, "-"), "0x") || strings.HasPrefix(strings.TrimPrefix(txt, "-"), "0X") {
		var n int64
		n, err = strconv.ParseInt(txt, 0, 64)
		f = float64(n)
	} else {
		f, err = strconv.ParseFloat(txt, 64)
	}
	if err != nil || txt == "" {
		return 0, false
	}
	p.i = j
	return f, true
}

func (p *parser) value() (any, error) {
	c := p.peek()
	switch {
	case c == 0:
		return nil, p.fail("unexpected end of file")
	case c == '{':
		return p.table()
	case c == '"' || c == '\'':
		return p.str()
	}
	switch n := p.name(); n {
	case "true":
		p.i += 4
		return true, nil
	case "false":
		p.i += 5
		return false, nil
	case "nil":
		p.i += 3
		return nil, nil
	}
	if f, ok := p.number(); ok {
		return f, nil
	}
	return nil, p.fail(fmt.Sprintf("unexpected %q", c))
}

func keyText(k any) (string, error) {
	switch v := k.(type) {
	case string:
		return v, nil
	case float64:
		if v == math.Trunc(v) && !math.IsInf(v, 0) {
			return strconv.FormatInt(int64(v), 10), nil
		}
		return strconv.FormatFloat(v, 'g', -1, 64), nil
	case bool:
		return strconv.FormatBool(v), nil
	}
	return "", fmt.Errorf("unsupported key")
}

func (p *parser) table() (any, error) {
	if err := p.expect('{'); err != nil {
		return nil, err
	}
	m := map[string]any{}
	var arr []any
	numeric := true // every key so far was a positive integer
	for {
		c := p.peek()
		if c == '}' {
			p.i++
			break
		}
		if c == 0 {
			return nil, p.fail("unterminated table")
		}
		if c == '[' {
			p.i++
			k, err := p.value()
			if err != nil {
				return nil, err
			}
			if err := p.expect(']'); err != nil {
				return nil, err
			}
			if err := p.expect('='); err != nil {
				return nil, err
			}
			v, err := p.value()
			if err != nil {
				return nil, err
			}
			if k == nil {
				return nil, p.fail("nil key")
			}
			if f, ok := k.(float64); !ok || f < 1 || f != math.Trunc(f) {
				numeric = false
			}
			ks, err := keyText(k)
			if err != nil {
				return nil, p.fail(err.Error())
			}
			if v != nil {
				m[ks] = v
			}
			continue
		}
		if n := p.name(); n != "" && n != "true" && n != "false" && n != "nil" {
			save := p.i
			p.i += len(n)
			if p.peek() == '=' && (p.i+1 >= len(p.s) || p.s[p.i+1] != '=') {
				p.i++
				v, err := p.value()
				if err != nil {
					return nil, err
				}
				numeric = false
				if v != nil {
					m[n] = v
				}
				continue
			}
			p.i = save
		}
		v, err := p.value()
		if err != nil {
			return nil, err
		}
		arr = append(arr, v)
	}
	// positional values take keys 1..n
	for i, v := range arr {
		if v != nil {
			m[strconv.Itoa(i+1)] = v
		}
	}
	if len(m) == 0 {
		return map[string]any{}, nil
	}
	if numeric || len(arr) > 0 && len(m) == len(arr) {
		if list, ok := asList(m); ok {
			return list, nil
		}
	}
	return m, nil
}

// asList turns {"1": a, "2": b, ...} into []any{a, b, ...} when the keys are exactly 1..n.
func asList(m map[string]any) ([]any, bool) {
	keys := make([]int, 0, len(m))
	for k := range m {
		n, err := strconv.Atoi(k)
		if err != nil || n < 1 {
			return nil, false
		}
		keys = append(keys, n)
	}
	sort.Ints(keys)
	for i, k := range keys {
		if k != i+1 {
			return nil, false
		}
	}
	out := make([]any, len(keys))
	for i := range keys {
		out[i] = m[strconv.Itoa(i+1)]
	}
	return out, true
}

// ParseSavedVariables returns every global the file assigns.
func ParseSavedVariables(data []byte) (map[string]any, error) {
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))
	p := &parser{s: data}
	out := map[string]any{}
	for p.peek() != 0 {
		n := p.name()
		if n == "" {
			return nil, p.fail("expected a variable name")
		}
		p.i += len(n)
		if err := p.expect('='); err != nil {
			return nil, err
		}
		v, err := p.value()
		if err != nil {
			return nil, err
		}
		out[n] = v
	}
	return out, nil
}
