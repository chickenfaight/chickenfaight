package update

import (
	"bytes"
	"crypto/ed25519"
	"encoding/base64"
	"errors"
	"fmt"
	"regexp"
	"strings"
)

// Release files signed by CI (BILC.md, "Updates"). The manifest names the version, so an old
// signed release can't be passed off as the latest one.
const (
	ManifestName  = "bilc-release.txt"
	SignatureName = "bilc-release.txt.sig"

	manifestHeader = "bilc release v1"
	maxManifest    = 64 << 10
)

var (
	// ErrBadSignature means the manifest isn't signed by a key this build trusts.
	ErrBadSignature = errors.New("the release isn't signed by a key this BILC trusts")

	versionLine  = regexp.MustCompile(`^version (0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`)
	checksumLine = regexp.MustCompile(`^([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)$`)
)

// Manifest is a verified release: its version and each file's SHA-256 (hex).
type Manifest struct {
	Version string
	SHA256  map[string]string
}

// TrustedKeys are the release signing public keys compiled into BILC. Each is base64 of a raw
// 32-byte ed25519 key; `go run ./cmd/bilc-sign keygen` makes one. Keep the old key listed for a
// release or two when rotating, so devices can update across the change.
func TrustedKeys() []ed25519.PublicKey {
	encoded := []string{
		// None yet: add the public key that matches the BILC_SIGNING_KEY secret (DEPLOYMENT.md).
	}
	keys := make([]ed25519.PublicKey, 0, len(encoded))
	for _, k := range encoded {
		key, err := ParsePublicKey(k)
		if err != nil {
			panic(err) // a typo in the list above; caught by tests
		}
		keys = append(keys, key)
	}
	return keys
}

// ParsePublicKey reads a base64 ed25519 public key.
func ParsePublicKey(encoded string) (ed25519.PublicKey, error) {
	raw, err := base64.StdEncoding.DecodeString(strings.TrimSpace(encoded))
	if err != nil || len(raw) != ed25519.PublicKeySize {
		return nil, errors.New("not a base64 ed25519 public key")
	}
	return ed25519.PublicKey(raw), nil
}

// ParsePrivateKey reads a base64 32-byte ed25519 seed, the form BILC_SIGNING_KEY holds.
func ParsePrivateKey(encoded string) (ed25519.PrivateKey, error) {
	raw, err := base64.StdEncoding.DecodeString(strings.TrimSpace(encoded))
	if err != nil || len(raw) != ed25519.SeedSize {
		return nil, errors.New("not a base64 ed25519 seed")
	}
	return ed25519.NewKeyFromSeed(raw), nil
}

// Sign builds the manifest for version from a sha256sum-style checksums.txt and signs it.
// It returns the manifest and its signature file, both as written to the release.
func Sign(key ed25519.PrivateKey, version string, checksums []byte) (manifest, signature []byte, err error) {
	var b bytes.Buffer
	fmt.Fprintf(&b, "%s\nversion %s\n", manifestHeader, version)
	for _, line := range strings.Split(strings.TrimRight(string(checksums), "\n"), "\n") {
		fmt.Fprintln(&b, line)
	}
	manifest = b.Bytes()
	if _, err := parseManifest(manifest); err != nil {
		return nil, nil, err
	}
	sig := ed25519.Sign(key, manifest)
	return manifest, []byte(base64.StdEncoding.EncodeToString(sig) + "\n"), nil
}

// Verify checks the signature against keys, then parses the manifest. Nothing in an unverified
// manifest is read.
func Verify(manifest, signature []byte, keys []ed25519.PublicKey) (Manifest, error) {
	sig, err := base64.StdEncoding.DecodeString(strings.TrimSpace(string(signature)))
	if err != nil || len(sig) != ed25519.SignatureSize {
		return Manifest{}, ErrBadSignature
	}
	for _, key := range keys {
		if ed25519.Verify(key, manifest, sig) {
			return parseManifest(manifest)
		}
	}
	return Manifest{}, ErrBadSignature
}

func parseManifest(manifest []byte) (Manifest, error) {
	invalid := func(why string) (Manifest, error) {
		return Manifest{}, fmt.Errorf("invalid release manifest: %s", why)
	}
	if len(manifest) > maxManifest {
		return invalid("too large")
	}
	text, ok := strings.CutSuffix(string(manifest), "\n")
	if !ok {
		return invalid("no final newline")
	}
	lines := strings.Split(text, "\n")
	if len(lines) < 3 || lines[0] != manifestHeader {
		return invalid("unknown format")
	}
	if !versionLine.MatchString(lines[1]) {
		return invalid("bad version line")
	}
	m := Manifest{Version: strings.TrimPrefix(lines[1], "version "), SHA256: map[string]string{}}
	for _, line := range lines[2:] {
		match := checksumLine.FindStringSubmatch(line)
		if match == nil {
			return invalid("bad checksum line")
		}
		if _, dup := m.SHA256[match[2]]; dup {
			return invalid("duplicate file " + match[2])
		}
		m.SHA256[match[2]] = match[1]
	}
	return m, nil
}
