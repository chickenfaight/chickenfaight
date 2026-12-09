// Command bilc-sign makes the release signing key and signs releases (BILC.md, "Updates";
// DEPLOYMENT.md, "BILC distribution"). It is a release tool and isn't shipped.
//
//	go run ./cmd/bilc-sign keygen -out key.txt
//	BILC_SIGNING_KEY=... go run ./cmd/bilc-sign sign -version 0.5.0 -dir dist
package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

func main() {
	if err := run(os.Args[1:], os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, "bilc-sign:", err)
		os.Exit(1)
	}
}

func run(args []string, stdout io.Writer) error {
	if len(args) == 0 {
		return errors.New("use bilc-sign keygen -out FILE, or bilc-sign sign -version X.Y.Z -dir DIR")
	}
	switch args[0] {
	case "keygen":
		flags := flag.NewFlagSet("keygen", flag.ContinueOnError)
		out := flags.String("out", "", "file for the private key (created, mode 0600)")
		if err := flags.Parse(args[1:]); err != nil {
			return err
		}
		if *out == "" {
			return errors.New("keygen needs -out FILE")
		}
		return keygen(*out, stdout)
	case "sign":
		flags := flag.NewFlagSet("sign", flag.ContinueOnError)
		version := flags.String("version", "", "release version, X.Y.Z")
		dir := flags.String("dir", "", "directory holding checksums.txt; the signed files are written here")
		if err := flags.Parse(args[1:]); err != nil {
			return err
		}
		if *version == "" || *dir == "" {
			return errors.New("sign needs -version and -dir")
		}
		return sign(os.Getenv("BILC_SIGNING_KEY"), *version, *dir, update.TrustedKeys(), stdout)
	default:
		return fmt.Errorf("unknown command %q", args[0])
	}
}

// keygen writes a new private key (base64 seed) to a new file and prints its public key, which
// goes in update.TrustedKeys.
func keygen(out string, stdout io.Writer) error {
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(out, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = fmt.Fprintln(f, base64.StdEncoding.EncodeToString(private.Seed()))
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	fmt.Fprintf(stdout, "Private key written to %s. Public key for update.TrustedKeys:\n%s\n", out, base64.StdEncoding.EncodeToString(public))
	return nil
}

// sign writes the manifest and signature beside checksums.txt, then verifies them with the keys
// BILC trusts, so a release signed by a key no BILC knows fails here instead of on players' machines.
func sign(encodedKey, version, dir string, trusted []ed25519.PublicKey, stdout io.Writer) error {
	if encodedKey == "" {
		return errors.New("BILC_SIGNING_KEY is not set")
	}
	key, err := update.ParsePrivateKey(encodedKey)
	if err != nil {
		return fmt.Errorf("BILC_SIGNING_KEY: %w", err)
	}
	checksums, err := os.ReadFile(filepath.Join(dir, "checksums.txt"))
	if err != nil {
		return err
	}
	manifest, signature, err := update.Sign(key, version, checksums)
	if err != nil {
		return err
	}
	if _, err := update.Verify(manifest, signature, trusted); err != nil {
		return errors.New("BILC_SIGNING_KEY's public key isn't in update.TrustedKeys, so no BILC would accept this release")
	}
	if err := os.WriteFile(filepath.Join(dir, update.ManifestName), manifest, 0o644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(dir, update.SignatureName), signature, 0o644); err != nil {
		return err
	}
	fmt.Fprintf(stdout, "Signed %s and %s for %s\n", update.ManifestName, update.SignatureName, version)
	return nil
}
