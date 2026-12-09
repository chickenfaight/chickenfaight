package main

import (
	"bytes"
	"crypto/ed25519"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

const checksums = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  bilc_linux_amd64.tar.gz\n"

// newKeyFile runs keygen and returns the private key file's contents and the public key.
func newKeyFile(t *testing.T) (string, ed25519.PublicKey) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "key.txt")
	var out bytes.Buffer
	if err := run([]string{"keygen", "-out", path}, &out); err != nil {
		t.Fatal(err)
	}
	private, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if info, _ := os.Stat(path); runtime.GOOS != "windows" && info.Mode().Perm() != 0o600 {
		t.Fatalf("key file mode = %v", info.Mode())
	}
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	public, err := update.ParsePublicKey(lines[len(lines)-1])
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(out.String(), strings.TrimSpace(string(private))) {
		t.Fatal("keygen printed the private key")
	}
	return string(private), public
}

func TestKeygenRefusesToOverwrite(t *testing.T) {
	path := filepath.Join(t.TempDir(), "key.txt")
	os.WriteFile(path, []byte("existing"), 0o600)
	if err := run([]string{"keygen", "-out", path}, &bytes.Buffer{}); err == nil {
		t.Fatal("overwrote a key file")
	}
}

func TestSignWritesAVerifiableRelease(t *testing.T) {
	private, public := newKeyFile(t)
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "checksums.txt"), []byte(checksums), 0o644)
	if err := sign(private, "0.5.0", dir, []ed25519.PublicKey{public}, &bytes.Buffer{}); err != nil {
		t.Fatal(err)
	}
	manifest, _ := os.ReadFile(filepath.Join(dir, update.ManifestName))
	sig, _ := os.ReadFile(filepath.Join(dir, update.SignatureName))
	m, err := update.Verify(manifest, sig, []ed25519.PublicKey{public})
	if err != nil || m.Version != "0.5.0" {
		t.Fatalf("manifest = %+v, %v", m, err)
	}
}

func TestSignRefusesAKeyBilcDoesNotTrust(t *testing.T) {
	private, _ := newKeyFile(t)
	_, other := newKeyFile(t)
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "checksums.txt"), []byte(checksums), 0o644)
	err := sign(private, "0.5.0", dir, []ed25519.PublicKey{other}, &bytes.Buffer{})
	if err == nil || !strings.Contains(err.Error(), "TrustedKeys") {
		t.Fatalf("err = %v", err)
	}
	if _, err := os.Stat(filepath.Join(dir, update.ManifestName)); err == nil {
		t.Fatal("wrote an unusable manifest")
	}
	if err := sign("", "0.5.0", dir, nil, &bytes.Buffer{}); err == nil || !strings.Contains(err.Error(), "not set") {
		t.Fatalf("err = %v", err)
	}
}
