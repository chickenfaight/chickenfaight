package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/chickenfaight/chickenfaight/bilc/internal/auth"
	"github.com/chickenfaight/chickenfaight/bilc/internal/config"
	"github.com/chickenfaight/chickenfaight/bilc/internal/conn"
)

type memStore map[string]string

func (m memStore) Load(id string) (string, error) {
	if token, ok := m[id]; ok {
		return token, nil
	}
	return "", auth.ErrNoCredentials
}
func (m memStore) Save(id, token string) error { m[id] = token; return nil }
func (m memStore) Delete(id string) error      { delete(m, id); return nil }

// fakeServer plays the server's BILC REST routes for one pairing code.
type fakeServer struct {
	*httptest.Server
	mu         sync.Mutex
	code       string
	refresh    string
	registered []map[string]string
	revoked    bool
}

func newFakeServer(t *testing.T) *fakeServer {
	f := &fakeServer{code: "ABCD2345"}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, `{"status":"healthy"}`)
	})
	mux.HandleFunc("POST /v1/bilc/register", func(w http.ResponseWriter, r *http.Request) {
		var body map[string]string
		json.NewDecoder(r.Body).Decode(&body)
		f.mu.Lock()
		defer f.mu.Unlock()
		if body["pairing_code"] != f.code {
			w.WriteHeader(http.StatusBadRequest)
			fmt.Fprint(w, `{"code":"PAIRING_CODE_INVALID","detail":"That pairing code is wrong, used, or expired."}`)
			return
		}
		f.code = "" // single use
		f.registered = append(f.registered, body)
		f.refresh = "refresh-1"
		fmt.Fprint(w, `{"bilc_id":"device-1","refresh_token":"refresh-1"}`)
	})
	mux.HandleFunc("POST /v1/bilc/token", func(w http.ResponseWriter, r *http.Request) {
		var body map[string]string
		json.NewDecoder(r.Body).Decode(&body)
		f.mu.Lock()
		defer f.mu.Unlock()
		if f.revoked || body["refresh_token"] != f.refresh {
			w.WriteHeader(http.StatusUnauthorized)
			fmt.Fprint(w, `{"code":"TOKEN_INVALID","detail":"This device isn't paired anymore."}`)
			return
		}
		f.refresh += "+"
		json.NewEncoder(w).Encode(map[string]any{
			"access_token": "access", "refresh_token": f.refresh, "expires_at": time.Now().Add(15 * time.Minute),
		})
	})
	f.Server = httptest.NewServer(mux)
	t.Cleanup(f.Close)
	return f
}

type harness struct {
	cli            *cli
	stdout, stderr *bytes.Buffer
	store          memStore
}

func newHarness(t *testing.T) *harness {
	h := &harness{stdout: &bytes.Buffer{}, stderr: &bytes.Buffer{}, store: memStore{}}
	h.cli = &cli{stdout: h.stdout, stderr: h.stderr, configDir: t.TempDir(), store: h.store}
	return h
}

func (h *harness) config(t *testing.T) config.Config {
	t.Helper()
	cfg, _, err := h.cli.loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	return cfg
}

func TestPairStoresCredentialsAndConfig(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL, "--name", "laptop"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stdout.String(), `Paired as "laptop"`) {
		t.Fatalf("stdout = %q", h.stdout.String())
	}
	cfg := h.config(t)
	if cfg.BilcID != "device-1" || cfg.ServerURL != server.URL {
		t.Fatalf("config = %+v", cfg)
	}
	if h.store["device-1"] != "refresh-1" {
		t.Fatalf("store = %v", h.store)
	}
	server.mu.Lock()
	got := server.registered[0]
	server.mu.Unlock()
	if got["device_name"] != "laptop" || got["platform"] != platform() || got["client_version"] != version {
		t.Fatalf("registered %v", got)
	}
	// The config file never holds the token, and only this user can read it.
	path := filepath.Join(h.cli.configDir, "config.json")
	data, _ := os.ReadFile(path)
	if strings.Contains(string(data), "refresh-1") {
		t.Fatal("config file contains the refresh token")
	}
	if info, _ := os.Stat(path); info.Mode().Perm() != 0o600 {
		t.Fatalf("config mode = %v", info.Mode().Perm())
	}
}

func TestPairRejectsWrongCode(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	err := h.cli.run([]string{"pair", "WRONG234", "--server", server.URL})
	if err == nil || !strings.Contains(err.Error(), "wrong, used, or expired") {
		t.Fatalf("error = %v", err)
	}
	if len(h.store) != 0 || h.config(t).BilcID != "" {
		t.Fatal("a failed pairing saved something")
	}
}

func TestPairRefusesWhenAlreadyPaired(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
	if err := h.cli.run([]string{"pair", "ABCD2345"}); err == nil || !strings.Contains(err.Error(), "already paired") {
		t.Fatalf("error = %v", err)
	}
}

func TestPairRequiresExplicitCustomServer(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	path := filepath.Join(h.cli.configDir, "config.json")
	if err := config.Save(path, config.Config{ServerURL: server.URL}); err != nil {
		t.Fatal(err)
	}
	if err := h.cli.run([]string{"pair", "ABCD2345"}); err == nil || !strings.Contains(err.Error(), "pass --server") {
		t.Fatalf("error = %v, want an explicit server requirement", err)
	}
	// The explicit retry with the same code succeeds because the first command never sent it.
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
}

func TestPairWarnsAboutPlainHTTPOverTheNetwork(t *testing.T) {
	h := newHarness(t)
	// .invalid never resolves, so pairing fails quickly after the warning.
	_ = h.cli.run([]string{"pair", "ABCD2345", "--server", "http://bilc-test.invalid"})
	if !strings.Contains(h.stderr.String(), "isn't HTTPS") {
		t.Fatalf("stderr = %q", h.stderr.String())
	}
}

func TestUnpairDeletesCredentials(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
	if err := h.cli.run([]string{"unpair"}); err != nil {
		t.Fatal(err)
	}
	if len(h.store) != 0 || h.config(t).BilcID != "" {
		t.Fatalf("store = %v, config = %+v", h.store, h.config(t))
	}
	if !strings.Contains(h.stdout.String(), "revoke this device") {
		t.Fatalf("stdout = %q", h.stdout.String())
	}
}

func TestStatusChecksTheServerAcceptsTheDevice(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
	h.stdout.Reset()
	if err := h.cli.run([]string{"status"}); err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"(reachable)", "server accepts this device", "Model:   not set"} {
		if !strings.Contains(h.stdout.String(), want) {
			t.Fatalf("stdout = %q, want %q", h.stdout.String(), want)
		}
	}
	// The check rotated the token, and the new one was stored.
	if h.store["device-1"] != "refresh-1+" {
		t.Fatalf("store = %v", h.store)
	}
}

func TestStatusForgetsARevokedDevice(t *testing.T) {
	server := newFakeServer(t)
	h := newHarness(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
	server.mu.Lock()
	server.revoked = true
	server.mu.Unlock()
	h.stdout.Reset()
	if err := h.cli.run([]string{"status"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stdout.String(), "Paired:  no; the server no longer accepts this device") {
		t.Fatalf("stdout = %q", h.stdout.String())
	}
	if len(h.store) != 0 || h.config(t).BilcID != "" {
		t.Fatal("revoked credentials were kept")
	}
}

func TestConfigDirOverrideKeepsDevicesApart(t *testing.T) {
	server := newFakeServer(t)
	first, second := t.TempDir(), t.TempDir()
	store := memStore{}
	run := func(dir string, args ...string) {
		t.Helper()
		t.Setenv(config.DirEnv, dir)
		c := &cli{stdout: &bytes.Buffer{}, stderr: &bytes.Buffer{}, store: store}
		if err := c.run(args); err != nil {
			t.Fatal(err)
		}
	}
	run(first, "pair", "ABCD2345", "--server", server.URL)
	run(second, "model", "set", "--model", "other")
	if _, err := os.Stat(filepath.Join(first, "config.json")); err != nil {
		t.Fatal(err)
	}
	t.Setenv(config.DirEnv, second)
	cfg, _, err := (&cli{}).loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.BilcID != "" || cfg.Model.Name != "other" {
		t.Fatalf("second directory shares the first's device: %+v", cfg)
	}
}

func TestModelSet(t *testing.T) {
	h := newHarness(t)
	if err := h.cli.run([]string{"model", "set", "--model", "llama3.2:3b"}); err != nil {
		t.Fatal(err)
	}
	if got := h.config(t).Model; got != (config.Model{BaseURL: config.DefaultModelURL, Name: "llama3.2:3b"}) {
		t.Fatalf("model = %+v", got)
	}
	if h.stderr.Len() != 0 {
		t.Fatalf("unexpected warning: %q", h.stderr.String())
	}
	if err := h.cli.run([]string{"model", "set", "--model", "big", "--url", "https://models.example.com/v1"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stderr.String(), "prompts will leave it") {
		t.Fatalf("stderr = %q", h.stderr.String())
	}
}

func TestModelAddRemoveAndList(t *testing.T) {
	h := newHarness(t)
	for _, args := range [][]string{
		{"model", "add", "llama3.2:3b"}, // no default yet, so it becomes the default
		{"model", "add", "--model", "qwen3:1.7b"},
		{"model", "add", "gemma3:4b"},
		{"model", "add", "qwen3:1.7b"}, // already offered: no change
	} {
		if err := h.cli.run(args); err != nil {
			t.Fatalf("%v: %v", args, err)
		}
	}
	if got := h.config(t).Offered(); !slices.Equal(got, []string{"llama3.2:3b", "qwen3:1.7b", "gemma3:4b"}) {
		t.Fatalf("offered = %v", got)
	}
	// Removing the default promotes the next model.
	if err := h.cli.run([]string{"model", "remove", "llama3.2:3b"}); err != nil {
		t.Fatal(err)
	}
	cfg := h.config(t)
	if cfg.Model.Name != "qwen3:1.7b" || !slices.Equal(cfg.Models, []string{"gemma3:4b"}) || cfg.Model.BaseURL != config.DefaultModelURL {
		t.Fatalf("config = %+v", cfg)
	}
	h.stdout.Reset()
	if err := h.cli.run([]string{"model", "list"}); err != nil {
		t.Fatal(err)
	}
	if h.stdout.String() != "qwen3:1.7b (default)\ngemma3:4b\n" {
		t.Fatalf("list = %q", h.stdout.String())
	}
	if err := h.cli.run([]string{"model", "remove", "nope"}); err == nil {
		t.Fatal("removing an unknown model should fail")
	}
}

func TestModelAddIsCapped(t *testing.T) {
	h := newHarness(t)
	for i := range config.MaxModels {
		if err := h.cli.run([]string{"model", "add", fmt.Sprintf("m%d", i)}); err != nil {
			t.Fatal(err)
		}
	}
	if err := h.cli.run([]string{"model", "add", "one-too-many"}); err == nil {
		t.Fatal("expected the cap to refuse")
	}
}

func TestModelSetValidates(t *testing.T) {
	for _, args := range [][]string{
		{"model", "set"},
		{"model", "set", "--model", "  "},
		{"model", "set", "--model", "m", "--url", "ftp://x"},
		{"model", "set", "--model", "m", "--url", "not a url"},
		{"model", "set", "--model", "m", "extra"},
	} {
		h := newHarness(t)
		if err := h.cli.run(args); err == nil {
			t.Fatalf("%v: expected an error", args)
		}
	}
}

func TestRunNeedsPairingAndModel(t *testing.T) {
	h := newHarness(t)
	if err := h.cli.run([]string{"run"}); !errors.Is(err, auth.ErrNotPaired) {
		t.Fatalf("error = %v", err)
	}
	server := newFakeServer(t)
	if err := h.cli.run([]string{"pair", "ABCD2345", "--server", server.URL}); err != nil {
		t.Fatal(err)
	}
	if err := h.cli.run([]string{"run"}); err == nil || !strings.Contains(err.Error(), "bilc model set") {
		t.Fatalf("error = %v", err)
	}
}

func TestRunChecksForUpdates(t *testing.T) {
	for name, tc := range map[string]struct {
		current string
		handler http.HandlerFunc
		notice  string
		err     error
	}{
		"newer version": {"0.1.0", releaseInfo(`"0.2.0"`), "BILC 0.2.0 is available (you have 0.1.0). To update: bilc update", nil},
		"up to date":    {"0.2.0", releaseInfo(`"0.2.0"`), "", nil},
		"too old":       {"0.0.9", releaseInfo(`"0.2.0"`), "", conn.ErrOutdated},
		"dev build":     {"dev", releaseInfo(`"0.2.0"`), "", nil},
		"check failed":  {"0.1.0", http.NotFound, "", nil},
	} {
		t.Run(name, func(t *testing.T) {
			srv := httptest.NewServer(tc.handler)
			defer srv.Close()
			h := newHarness(t)
			err := h.cli.checkForUpdate(context.Background(), srv.URL, tc.current, false)
			if !errors.Is(err, tc.err) {
				t.Fatalf("err = %v, want %v", err, tc.err)
			}
			if tc.notice == "" && h.stderr.Len() != 0 || !strings.Contains(h.stderr.String(), tc.notice) {
				t.Fatalf("stderr = %q, want %q", h.stderr.String(), tc.notice)
			}
		})
	}
}

func TestFailedUpdateCheckIsOnlyShownWhenVerbose(t *testing.T) {
	h := newHarness(t)
	if err := h.cli.checkForUpdate(context.Background(), "http://127.0.0.1:1", "0.1.0", true); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stderr.String(), "Couldn't check for updates") {
		t.Fatalf("stderr = %q", h.stderr.String())
	}
}

func releaseInfo(version string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprintf(w, `{"version":%s,"min_supported_version":"0.1.0","protocol_version":1,"assets":[]}`, version)
	}
}

func TestSocketURL(t *testing.T) {
	for in, want := range map[string]string{
		"http://localhost:8000":        "ws://localhost:8000/v1/bilc/ws",
		"https://api.example.com/":     "wss://api.example.com/v1/bilc/ws",
		"https://example.com/chicken/": "wss://example.com/chicken/v1/bilc/ws",
	} {
		u, err := config.ParseHTTPURL(in)
		if err != nil {
			t.Fatal(err)
		}
		if got := socketURL(u); got != want {
			t.Errorf("socketURL(%s) = %s, want %s", in, got, want)
		}
	}
}
