package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/chickenfaight/chickenfaight/bilc/internal/config"
	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

// useServer points h's config at a fake game server answering releases/latest with minimum, or at
// a closed port when minimum is empty, so no test asks a real server on localhost.
func useServer(t *testing.T, h *harness, minimum string) {
	t.Helper()
	url := "http://127.0.0.1:1"
	if minimum != "" {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprintf(w, `{"version":"0.7.0","min_supported_version":%q,"protocol_version":1,"assets":[]}`, minimum)
		}))
		t.Cleanup(srv.Close)
		url = srv.URL
	}
	_, path, err := h.cli.loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	if err := config.Save(path, config.Config{ServerURL: url}); err != nil {
		t.Fatal(err)
	}
}

func setVersion(t *testing.T, v string) {
	old := version
	version = v
	t.Cleanup(func() { version = old })
}

// serveRelease puts a signed release of a stand-in bilc in a folder, served at BILC_DOWNLOAD_URL
// the way the release workflow checks install.sh.
func serveRelease(t *testing.T, releaseVersion string) ed25519.PublicKey {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	body := []byte("#!/bin/sh\necho 'bilc " + releaseVersion + "'\n")
	var archive bytes.Buffer
	gz := gzip.NewWriter(&archive)
	tw := tar.NewWriter(gz)
	tw.WriteHeader(&tar.Header{Name: "bilc", Mode: 0o755, Size: int64(len(body)), Typeflag: tar.TypeReg})
	tw.Write(body)
	tw.Close()
	gz.Close()
	asset := update.AssetName(runtime.GOOS, runtime.GOARCH)
	sum := sha256.Sum256(archive.Bytes())
	manifest, sig, err := update.Sign(private, releaseVersion, []byte(hex.EncodeToString(sum[:])+"  "+asset+"\n"))
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	for name, data := range map[string][]byte{asset: archive.Bytes(), update.ManifestName: manifest, update.SignatureName: sig} {
		if err := os.WriteFile(filepath.Join(dir, name), data, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	srv := httptest.NewServer(http.FileServer(http.Dir(dir)))
	t.Cleanup(srv.Close)
	t.Setenv("BILC_DOWNLOAD_URL", srv.URL)
	return public
}

func TestUpdateInstallsTheLatestRelease(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("runs a shell script as the new binary")
	}
	setVersion(t, "0.4.0")
	h := newHarness(t)
	useServer(t, h, "0.1.0")
	h.cli.releaseKeys = []ed25519.PublicKey{serveRelease(t, "0.5.0")}
	h.cli.executable = filepath.Join(t.TempDir(), "bilc")
	os.WriteFile(h.cli.executable, []byte("old"), 0o755)
	if err := h.cli.run([]string{"update"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stdout.String(), "Updated BILC 0.4.0 to 0.5.0") {
		t.Fatalf("stdout = %q", h.stdout.String())
	}
	if got, _ := os.ReadFile(h.cli.executable); !strings.Contains(string(got), "bilc 0.5.0") {
		t.Fatalf("binary = %q", got)
	}
}

func TestUpdateWhenUpToDate(t *testing.T) {
	for _, current := range []string{"0.5.0", "0.6.0"} {
		setVersion(t, current)
		h := newHarness(t)
		useServer(t, h, "0.1.0")
		h.cli.releaseKeys = []ed25519.PublicKey{serveRelease(t, "0.5.0")}
		h.cli.executable = filepath.Join(t.TempDir(), "bilc")
		os.WriteFile(h.cli.executable, []byte("old"), 0o755)
		if err := h.cli.run([]string{"update"}); err != nil {
			t.Fatal(err)
		}
		if got := h.stdout.String(); got != "BILC "+current+" is up to date.\n" {
			t.Fatalf("stdout = %q", got)
		}
		if got, _ := os.ReadFile(h.cli.executable); string(got) != "old" {
			t.Fatalf("binary changed")
		}
	}
}

func TestUpdateRefusesAnUntrustedRelease(t *testing.T) {
	setVersion(t, "0.4.0")
	serveRelease(t, "0.5.0")
	other, _, _ := ed25519.GenerateKey(rand.Reader)
	h := newHarness(t)
	useServer(t, h, "0.1.0")
	h.cli.releaseKeys = []ed25519.PublicKey{other}
	h.cli.executable = filepath.Join(t.TempDir(), "bilc")
	if err := h.cli.run([]string{"update"}); err == nil || !strings.Contains(err.Error(), "isn't signed") {
		t.Fatalf("err = %v", err)
	}
}

func TestUpdateRefusesDevBuildsAndArguments(t *testing.T) {
	setVersion(t, "dev")
	h := newHarness(t)
	if err := h.cli.run([]string{"update"}); err == nil || !strings.Contains(err.Error(), "development build") {
		t.Fatalf("err = %v", err)
	}
	if err := h.cli.run([]string{"update", "now"}); err == nil {
		t.Fatal("accepted an argument")
	}
}

// Someone controlling GitHub's "latest" could point it at an old signed release that is still newer
// than the device's own; the server's minimum stops that.
func TestUpdateRefusesAReleaseBelowTheServerMinimum(t *testing.T) {
	setVersion(t, "0.4.0")
	h := newHarness(t)
	useServer(t, h, "0.6.0")
	h.cli.releaseKeys = []ed25519.PublicKey{serveRelease(t, "0.5.0")}
	h.cli.executable = filepath.Join(t.TempDir(), "bilc")
	os.WriteFile(h.cli.executable, []byte("old"), 0o755)
	err := h.cli.run([]string{"update"})
	if err == nil || !strings.Contains(err.Error(), "older than the server's minimum (0.6.0)") {
		t.Fatalf("err = %v", err)
	}
	if got, _ := os.ReadFile(h.cli.executable); string(got) != "old" {
		t.Fatalf("binary changed")
	}
}

func TestUpdateGoesAheadWhenTheServerIsUnreachable(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("runs a shell script as the new binary")
	}
	setVersion(t, "0.4.0")
	h := newHarness(t)
	useServer(t, h, "")
	h.cli.releaseKeys = []ed25519.PublicKey{serveRelease(t, "0.5.0")}
	h.cli.executable = filepath.Join(t.TempDir(), "bilc")
	os.WriteFile(h.cli.executable, []byte("old"), 0o755)
	if err := h.cli.run([]string{"update"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(h.stderr.String(), "updating anyway") || !strings.Contains(h.stdout.String(), "to 0.5.0") {
		t.Fatalf("stdout = %q, stderr = %q", h.stdout.String(), h.stderr.String())
	}
}
