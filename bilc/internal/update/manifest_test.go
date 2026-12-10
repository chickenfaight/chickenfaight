package update

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"strings"
	"testing"
)

const sumA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func newKey(t *testing.T) (ed25519.PublicKey, ed25519.PrivateKey) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return public, private
}

func TestTrustedKeysParse(t *testing.T) {
	TrustedKeys() // panics on a malformed entry
}

func TestSignAndVerify(t *testing.T) {
	public, private := newKey(t)
	manifest, sig, err := Sign(private, "0.5.0", []byte(sumA+"  bilc_linux_amd64.tar.gz\n"))
	if err != nil {
		t.Fatal(err)
	}
	if want := "bilc release v1\nversion 0.5.0\n" + sumA + "  bilc_linux_amd64.tar.gz\n"; string(manifest) != want {
		t.Fatalf("manifest = %q", manifest)
	}
	m, err := Verify(manifest, sig, []ed25519.PublicKey{public})
	if err != nil {
		t.Fatal(err)
	}
	if m.Version != "0.5.0" || m.SHA256["bilc_linux_amd64.tar.gz"] != sumA {
		t.Fatalf("manifest = %+v", m)
	}
}

func TestVerifyRejects(t *testing.T) {
	public, private := newKey(t)
	other, _ := newKey(t)
	manifest, sig, err := Sign(private, "0.5.0", []byte(sumA+"  bilc_linux_amd64.tar.gz\n"))
	if err != nil {
		t.Fatal(err)
	}
	for name, tc := range map[string]struct {
		manifest, sig []byte
		keys          []ed25519.PublicKey
	}{
		"another key":         {manifest, sig, []ed25519.PublicKey{other}},
		"no keys":             {manifest, sig, nil},
		"changed version":     {[]byte(strings.Replace(string(manifest), "0.5.0", "0.6.0", 1)), sig, []ed25519.PublicKey{public}},
		"changed checksum":    {[]byte(strings.Replace(string(manifest), "aaaa", "bbbb", 1)), sig, []ed25519.PublicKey{public}},
		"garbage signature":   {manifest, []byte("not base64!"), []ed25519.PublicKey{public}},
		"truncated signature": {manifest, []byte(base64.StdEncoding.EncodeToString([]byte("short"))), []ed25519.PublicKey{public}},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Verify(tc.manifest, tc.sig, tc.keys); !errors.Is(err, ErrBadSignature) {
				t.Fatalf("err = %v, want ErrBadSignature", err)
			}
		})
	}
	// Any listed key will do, so a rotation can keep the old one for a while.
	if _, err := Verify(manifest, sig, []ed25519.PublicKey{other, public}); err != nil {
		t.Fatal(err)
	}
}

func TestSignRefusesBadInput(t *testing.T) {
	_, private := newKey(t)
	for name, tc := range map[string]struct{ version, checksums string }{
		"bad version":    {"v0.5", sumA + "  bilc_linux_amd64.tar.gz\n"},
		"no files":       {"0.5.0", ""},
		"bad checksum":   {"0.5.0", "abc  bilc_linux_amd64.tar.gz\n"},
		"path in name":   {"0.5.0", sumA + "  ../bilc\n"},
		"duplicate file": {"0.5.0", sumA + "  a.zip\n" + sumA + "  a.zip\n"},
		"one space":      {"0.5.0", sumA + " a.zip\n"},
		"leading zero":   {"0.05.0", sumA + "  a.zip\n"},
	} {
		t.Run(name, func(t *testing.T) {
			if _, _, err := Sign(private, tc.version, []byte(tc.checksums)); err == nil {
				t.Fatal("signed")
			}
		})
	}
}

func TestParseManifestNeedsHeaderAndNewline(t *testing.T) {
	for _, text := range []string{
		"bilc release v2\nversion 0.5.0\n" + sumA + "  a.zip\n",
		"bilc release v1\nversion 0.5.0\n" + sumA + "  a.zip",
		"bilc release v1\nversion 0.5.0\n" + sumA + "  a.zip\n\n",
	} {
		if _, err := parseManifest([]byte(text)); err == nil {
			t.Errorf("parsed %q", text)
		}
	}
}

func TestParseKeys(t *testing.T) {
	public, private := newKey(t)
	got, err := ParsePublicKey(base64.StdEncoding.EncodeToString(public) + "\n")
	if err != nil || !got.Equal(public) {
		t.Fatalf("public = %v, %v", got, err)
	}
	priv, err := ParsePrivateKey(base64.StdEncoding.EncodeToString(private.Seed()))
	if err != nil || !priv.Equal(private) {
		t.Fatalf("private = %v", err)
	}
	if _, err := ParsePublicKey("c2hvcnQ="); err == nil {
		t.Fatal("parsed a short key")
	}
	if _, err := ParsePrivateKey(base64.StdEncoding.EncodeToString(private)); err == nil {
		t.Fatal("parsed a 64-byte key as a seed")
	}
}
