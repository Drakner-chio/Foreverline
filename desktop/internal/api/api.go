// Package api talks to app.foreverline.de.
package api

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

var (
	ErrKey       = errors.New("upload key is missing or not accepted")
	ErrNotLive   = errors.New("this addon is not on foreverline.de yet")
	ErrRejected  = errors.New("the server rejected the data")
	ErrTemporary = errors.New("server not reachable")
)

type Client struct {
	Base    string
	Key     string
	Version string
	HTTP    *http.Client
}

func (c *Client) http() *http.Client {
	if c.HTTP != nil {
		return c.HTTP
	}
	return &http.Client{Timeout: 60 * time.Second}
}

func (c *Client) do(method, path string, body []byte) (*http.Response, error) {
	if c.Key == "" {
		return nil, ErrKey
	}
	req, err := http.NewRequest(method, strings.TrimRight(c.Base, "/")+path, bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+c.Key)
	req.Header.Set("User-Agent", "ForeverlineApp/"+c.Version)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := c.http().Do(req)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrTemporary, err)
	}
	return resp, nil
}

func classify(resp *http.Response) error {
	switch {
	case resp.StatusCode == 200:
		return nil
	case resp.StatusCode == 401 || resp.StatusCode == 403:
		return ErrKey
	case resp.StatusCode == 404:
		return ErrNotLive
	case resp.StatusCode == 413 || resp.StatusCode == 422 || resp.StatusCode == 400:
		var e struct {
			Error string `json:"error"`
		}
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		json.Unmarshal(b, &e)
		if e.Error != "" {
			return fmt.Errorf("%w: %s", ErrRejected, e.Error)
		}
		return ErrRejected
	}
	return fmt.Errorf("%w (HTTP %d)", ErrTemporary, resp.StatusCode)
}

// Upload sends one module's data. The body is what the server answered.
func (c *Client) Upload(module string, payload []byte) (map[string]any, error) {
	resp, err := c.do("POST", "/api/"+module+"/upload", payload)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if err := classify(resp); err != nil {
		return nil, err
	}
	var out map[string]any
	json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&out)
	return out, nil
}

// InGame fetches the data for the ForeverlineData addon.
func (c *Client) InGame() (map[string]any, error) { return c.get("/api/ingame") }

// Sims fetches the player's own Simline results: {"pending": n, "online": bool, "chars": {...}}.
func (c *Client) Sims() (map[string]any, error) { return c.get("/api/simline/results") }

func (c *Client) get(path string) (map[string]any, error) {
	resp, err := c.do("GET", path, nil)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if err := classify(resp); err != nil {
		return nil, err
	}
	var out map[string]any
	if err := json.NewDecoder(io.LimitReader(resp.Body, 16<<20)).Decode(&out); err != nil {
		return nil, fmt.Errorf("%w: bad answer", ErrTemporary)
	}
	return out, nil
}
