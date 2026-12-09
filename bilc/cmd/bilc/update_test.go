package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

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
