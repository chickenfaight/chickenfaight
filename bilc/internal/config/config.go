// Package config loads and saves BILC's config file. It never holds secrets;
// the refresh token lives in the credential store (internal/auth).
package config

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net"
	"net/url"
	"os"
	"path/filepath"
	"slices"
)

// DefaultModelURL is local Ollama's OpenAI-compatible endpoint.
const DefaultModelURL = "http://127.0.0.1:11434/v1"

type Model struct {
	BaseURL string `json:"base_url"`
	Name    string `json:"name"`
}

type Config struct {
	ServerURL string `json:"server_url"`
	// The default model; Models are more models offered from the same server.
	Model  Model    `json:"model"`
	Models []string `json:"models,omitempty"`
	BilcID string   `json:"bilc_id,omitempty"`
}

// MaxModels is the most models one device offers (PROTOCOL.md, HELLO.models).
const MaxModels = 16

// Remove stops offering a model, making the next one the default if it was; false if it wasn't offered.
func (c *Config) Remove(name string) bool {
	offered := c.Offered()
	if !slices.Contains(offered, name) {
		return false
	}
	rest := slices.DeleteFunc(offered, func(n string) bool { return n == name })
	c.Model.Name, c.Models = "", nil
	if len(rest) > 0 {
		c.Model.Name, c.Models = rest[0], rest[1:]
	}
	return true
}

// Offered is every model name this device plays with, default first, each once.
func (c Config) Offered() []string {
	var names []string
	seen := map[string]bool{}
	for _, name := range append([]string{c.Model.Name}, c.Models...) {
		if name != "" && !seen[name] {
			seen[name] = true
			names = append(names, name)
		}
	}
	return names
}

// DirEnv overrides the config directory, on every OS, so one machine can run
// several devices. os.UserConfigDir can't do that portably: macOS ignores
// XDG_CONFIG_HOME.
const DirEnv = "BILC_CONFIG_DIR"

// Dir is $BILC_CONFIG_DIR if set, else os.UserConfigDir()/chickenfaight/bilc.
func Dir() (string, error) {
	if dir := os.Getenv(DirEnv); dir != "" {
		if !filepath.IsAbs(dir) {
			// A relative path would silently mean a different device in each directory.
			return "", fmt.Errorf("%s must be an absolute path, got %q", DirEnv, dir)
		}
		return dir, nil
	}
	base, err := os.UserConfigDir()
	if err != nil {
		return "", fmt.Errorf("find config directory: %w", err)
	}
	return filepath.Join(base, "chickenfaight", "bilc"), nil
}

// Load reads the config at path. A missing file gives defaults, with
// serverURL as the server.
func Load(path, serverURL string) (Config, error) {
	cfg := Config{ServerURL: serverURL, Model: Model{BaseURL: DefaultModelURL}}
	// Establish a trusted directory before using either config or fallback credentials.
	if err := prepareDirectory(filepath.Dir(path)); err != nil {
		return Config{}, err
	}
	info, err := os.Lstat(path)
	if errors.Is(err, fs.ErrNotExist) {
		return cfg, nil
	}
	if err != nil {
		return Config{}, fmt.Errorf("inspect config: %w", err)
	}
	if !info.Mode().IsRegular() || !trustedConfigFile(info) {
		return Config{}, fmt.Errorf("unsafe config file %q: use a regular file owned by you and writable only by you", path)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return Config{}, fmt.Errorf("read config: %w", err)
	}
	if err := json.Unmarshal(data, &cfg); err != nil {
		return Config{}, fmt.Errorf("config %s is not valid JSON: %w", path, err)
	}
	return cfg, nil
}

// Save writes the config atomically, readable only by this user.
func Save(path string, cfg Config) error {
	if err := prepareDirectory(filepath.Dir(path)); err != nil {
		return err
	}
	data, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".config-*.json")
	if err != nil {
		return fmt.Errorf("write config: %w", err)
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(append(data, '\n')); err != nil {
		tmp.Close()
		return fmt.Errorf("write config: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("write config: %w", err)
	}
	if err := os.Rename(tmp.Name(), path); err != nil {
		return fmt.Errorf("write config: %w", err)
	}
	return nil
}

// ParseHTTPURL accepts only absolute http(s) URLs with a host.
func ParseHTTPURL(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return nil, fmt.Errorf("%q is not an http:// or https:// URL", raw)
	}
	return u, nil
}

// IsLoopback reports whether the URL's host is this machine.
func IsLoopback(u *url.URL) bool {
	host := u.Hostname()
	if host == "localhost" {
		return true
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}
