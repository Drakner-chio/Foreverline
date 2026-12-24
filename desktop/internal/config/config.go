// Package config keeps the app's settings in %APPDATA%\Foreverline\config.json.
// The upload key is stored encrypted for the Windows user (DPAPI).
package config

import (
	"encoding/base64"
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
)

const DefaultServer = "https://app.foreverline.de"

type Config struct {
	Server    string   `json:"server,omitempty"`
	GameDir   string   `json:"gameDir,omitempty"`
	KeyEnc    string   `json:"key,omitempty"`      // DPAPI-protected, base64
	Disabled  []string `json:"disabled,omitempty"` // module ids the player switched off
	Autostart *bool    `json:"autostart,omitempty"`
	// The player wants the app to install the Simline addon and keep it up to date.
	SimlineAddon bool              `json:"simlineAddon,omitempty"`
	Uploaded     map[string]string `json:"uploaded,omitempty"` // "<src>/<module>" -> hash of the last accepted upload

	mu   sync.Mutex
	path string
}

// Dir is the app's folder (settings, log).
func Dir() string {
	base, err := os.UserConfigDir()
	if err != nil {
		base = "."
	}
	return filepath.Join(base, "Foreverline")
}

func Load() (*Config, error) {
	c := &Config{path: filepath.Join(Dir(), "config.json"), Uploaded: map[string]string{}}
	data, err := os.ReadFile(c.path)
	if os.IsNotExist(err) {
		return c, nil
	}
	if err != nil {
		return c, err
	}
	if err := json.Unmarshal(data, c); err != nil {
		return c, err
	}
	if c.Uploaded == nil {
		c.Uploaded = map[string]string{}
	}
	return c, nil
}

// LoadFrom is for tests.
func LoadFrom(path string) *Config { return &Config{path: path, Uploaded: map[string]string{}} }

func (c *Config) Save() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if err := os.MkdirAll(filepath.Dir(c.path), 0o700); err != nil {
		return err
	}
	data, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	tmp := c.path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, c.path)
}

func (c *Config) ServerURL() string {
	if s := os.Getenv("FOREVERLINE_SERVER"); s != "" {
		return s
	}
	if c.Server != "" {
		return c.Server
	}
	return DefaultServer
}

func (c *Config) Key() string {
	if c.KeyEnc == "" {
		return ""
	}
	raw, err := base64.StdEncoding.DecodeString(c.KeyEnc)
	if err != nil {
		return ""
	}
	plain, err := unprotect(raw)
	if err != nil {
		return ""
	}
	return string(plain)
}

func (c *Config) SetKey(key string) error {
	if key == "" {
		c.KeyEnc = ""
		return nil
	}
	enc, err := protect([]byte(key))
	if err != nil {
		return err
	}
	c.KeyEnc = base64.StdEncoding.EncodeToString(enc)
	return nil
}

func (c *Config) Enabled(module string) bool {
	for _, d := range c.Disabled {
		if d == module {
			return false
		}
	}
	return true
}

func (c *Config) AutostartOn() bool { return c.Autostart == nil || *c.Autostart }

func (c *Config) LastHash(k string) string {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.Uploaded[k]
}

func (c *Config) SetHash(k, h string) {
	c.mu.Lock()
	c.Uploaded[k] = h
	c.mu.Unlock()
}
