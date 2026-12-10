package update

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// fakeBilc is a stand-in binary that reports a version, as `bilc version` does.
func fakeBilc(version string) []byte {
	return []byte("#!/bin/sh\necho 'bilc " + version + "'\n")
}

func tarGz(t *testing.T, name string, body []byte) []byte {
	t.Helper()
	var b bytes.Buffer
	gz := gzip.NewWriter(&b)
	tw := tar.NewWriter(gz)
	if err := tw.WriteHeader(&tar.Header{Name: name, Mode: 0o755, Size: int64(len(body)), Typeflag: tar.TypeReg}); err != nil {
		t.Fatal(err)
	}
	tw.Write(body)
	tw.Close()
	gz.Close()
	return b.Bytes()
}

func zipped(t *testing.T, name string, body []byte) []byte {
	t.Helper()
	var b bytes.Buffer
	zw := zip.NewWriter(&b)
	w, err := zw.Create(name)
	if err != nil {
		t.Fatal(err)
	}
	w.Write(body)
	zw.Close()
	return b.Bytes()
}

// release serves a signed release laid out as on GitHub: the manifest at latest/download, the
// archive under download/bilc/v<version>.
type fakeRelease struct {
	srv      *httptest.Server
	key      ed25519.PublicKey
	files    map[string][]byte
	requests []string
}

func newRelease(t *testing.T, version string, archive []byte, sumOverride string) *fakeRelease {
	t.Helper()
	public, private := newKey(t)
	asset := AssetName("linux", "amd64")
	sum := sha256.Sum256(archive)
	digest := hex.EncodeToString(sum[:])
	if sumOverride != "" {
		digest = sumOverride
	}
	manifest, sig, err := Sign(private, version, []byte(digest+"  "+asset+"\n"))
	if err != nil {
		t.Fatal(err)
	}
	r := &fakeRelease{key: public, files: map[string][]byte{
		"/releases/latest/download/" + ManifestName:         manifest,
		"/releases/latest/download/" + SignatureName:        sig,
		"/releases/download/bilc/v" + version + "/" + asset: archive,
	}}
	r.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		r.requests = append(r.requests, req.URL.Path)
		body, ok := r.files[req.URL.Path]
		if !ok {
			http.NotFound(w, req)
			return
		}
		w.Write(body)
	}))
	t.Cleanup(r.srv.Close)
	return r
}

func installed(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "bilc")
	if err := os.WriteFile(path, fakeBilc("0.4.0"), 0o755); err != nil {
		t.Fatal(err)
	}
	return path
}

func (r *fakeRelease) updater(executable string) *Updater {
	return &Updater{
		Client:      r.srv.Client(),
		ReleasesURL: r.srv.URL + "/releases",
		Keys:        []ed25519.PublicKey{r.key},
		Executable:  executable,
		GOOS:        "linux",
		GOARCH:      "amd64",
	}
}

func skipUnlessUnix(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("runs a shell script as the new binary")
	}
}

func TestInstallReplacesTheBinary(t *testing.T) {
	skipUnlessUnix(t)
	r := newRelease(t, "0.5.0", tarGz(t, "bilc", fakeBilc("0.5.0")), "")
	exe := installed(t)
	u := r.updater(exe)
	m, err := u.Latest(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !Newer(m, "0.4.0") {
		t.Fatalf("0.5.0 not newer than 0.4.0")
	}
	if err := u.Install(context.Background(), m); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(exe); !bytes.Equal(got, fakeBilc("0.5.0")) {
		t.Fatalf("binary = %q", got)
	}
	if info, _ := os.Stat(exe); info.Mode().Perm() != 0o755 {
		t.Fatalf("mode = %v", info.Mode())
	}
	entries, _ := os.ReadDir(filepath.Dir(exe))
	if len(entries) != 1 {
		t.Fatalf("left files behind: %v", entries)
	}
	want := []string{"/releases/latest/download/" + ManifestName, "/releases/latest/download/" + SignatureName, "/releases/download/bilc/v0.5.0/bilc_linux_amd64.tar.gz"}
	if fmt.Sprint(r.requests) != fmt.Sprint(want) {
		t.Fatalf("requests = %v", r.requests)
	}
}

func TestInstallLeavesTheBinaryOnFailure(t *testing.T) {
	skipUnlessUnix(t)
	good := tarGz(t, "bilc", fakeBilc("0.5.0"))
	for name, tc := range map[string]struct {
		archive []byte
		sum     string
		err     string
	}{
		"checksum mismatch":    {good, sumA, "doesn't match its signed checksum"},
		"says another version": {tarGz(t, "bilc", fakeBilc("0.4.9")), "", "reports"},
		"doesn't run":          {tarGz(t, "bilc", []byte("\x7fELF not really")), "", "doesn't run"},
		"no bilc inside":       {tarGz(t, "README", []byte("hi")), "", "no bilc inside"},
		"not an archive":       {[]byte("<html>"), "", "bilc_linux_amd64.tar.gz: "},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRelease(t, "0.5.0", tc.archive, tc.sum)
			exe := installed(t)
			u := r.updater(exe)
			m, err := u.Latest(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			err = u.Install(context.Background(), m)
			if err == nil || !strings.Contains(err.Error(), tc.err) {
				t.Fatalf("err = %v, want %q", err, tc.err)
			}
			if got, _ := os.ReadFile(exe); !bytes.Equal(got, fakeBilc("0.4.0")) {
				t.Fatalf("binary changed to %q", got)
			}
			if entries, _ := os.ReadDir(filepath.Dir(exe)); len(entries) != 1 {
				t.Fatalf("left files behind: %v", entries)
			}
		})
	}
}

func TestLatestNeedsATrustedSignature(t *testing.T) {
	r := newRelease(t, "0.5.0", []byte("x"), "")
	other, _ := newKey(t)
	u := r.updater(installed(t))
	u.Keys = []ed25519.PublicKey{other}
	if _, err := u.Latest(context.Background()); !errors.Is(err, ErrBadSignature) {
		t.Fatalf("err = %v", err)
	}
	u.Keys = nil
	if _, err := u.Latest(context.Background()); err == nil || !strings.Contains(err.Error(), "no release signing key") {
		t.Fatalf("err = %v", err)
	}
}

func TestLatestReportsMissingRelease(t *testing.T) {
	r := newRelease(t, "0.5.0", []byte("x"), "")
	r.files = map[string][]byte{}
	if _, err := r.updater(installed(t)).Latest(context.Background()); err == nil || !strings.Contains(err.Error(), "HTTP 404") {
		t.Fatalf("err = %v", err)
	}
}

func TestDownloadURLServesFilesDirectly(t *testing.T) {
	u := &Updater{ReleasesURL: "https://github.com/o/r/releases/", DownloadURL: "http://127.0.0.1:8799/"}
	if got := u.url("0.5.0", "a.zip"); got != "http://127.0.0.1:8799/a.zip" {
		t.Fatal(got)
	}
	u.DownloadURL = ""
	if got := u.url("", ManifestName); got != "https://github.com/o/r/releases/latest/download/bilc-release.txt" {
		t.Fatal(got)
	}
	if got := u.url("0.5.0", "a.zip"); got != "https://github.com/o/r/releases/download/bilc/v0.5.0/a.zip" {
		t.Fatal(got)
	}
}

func TestNewer(t *testing.T) {
	for _, tc := range []struct {
		latest, current string
		want            bool
	}{
		{"0.5.0", "0.4.0", true},
		{"0.10.0", "0.9.0", true},
		{"0.5.0", "0.5.0", false},
		{"0.4.0", "0.5.0", false}, // never downgrade
		{"0.5.0", "dev", false},
	} {
		if got := Newer(Manifest{Version: tc.latest}, tc.current); got != tc.want {
			t.Errorf("Newer(%s, %s) = %v", tc.latest, tc.current, got)
		}
	}
}

func TestManagedInstallsAreRefused(t *testing.T) {
	for _, tc := range []struct {
		path, goos string
		managed    bool
	}{
		{"/usr/bin/bilc", "linux", true},
		{"/usr/local/bin/bilc", "linux", false},
		{"/home/a/.local/bin/bilc", "linux", false},
		{"/Applications/BILC.app/Contents/MacOS/bilc", "darwin", true},
		{"/opt/homebrew/bin/bilc", "darwin", false},
	} {
		if got := errors.Is(managed(tc.path, tc.goos), ErrManaged); got != tc.managed {
			t.Errorf("managed(%s) = %v", tc.path, got)
		}
	}
}

func TestExtractZip(t *testing.T) {
	got, err := extract(zipped(t, "bilc.exe", []byte("exe")), "windows")
	if err != nil || string(got) != "exe" {
		t.Fatalf("got %q, %v", got, err)
	}
	if _, err := extract(zipped(t, "other.exe", []byte("exe")), "windows"); err == nil {
		t.Fatal("extracted from a zip without bilc.exe")
	}
}

func TestReplaceOnWindowsMovesTheOldBinaryAside(t *testing.T) {
	dir := t.TempDir()
	current, next := filepath.Join(dir, "bilc.exe"), filepath.Join(dir, "new.exe")
	os.WriteFile(current, []byte("old"), 0o755)
	os.WriteFile(current+".old", []byte("older"), 0o755)
	os.WriteFile(next, []byte("new"), 0o755)
	if err := replace(next, current, "windows"); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(current); string(got) != "new" {
		t.Fatalf("current = %q", got)
	}
	if got, _ := os.ReadFile(current + ".old"); string(got) != "old" {
		t.Fatalf("old = %q", got)
	}
	// A failed second rename puts the old binary back.
	if err := replace(filepath.Join(dir, "missing.exe"), current, "windows"); err == nil {
		t.Fatal("replaced from a missing file")
	}
	if got, _ := os.ReadFile(current); string(got) != "new" {
		t.Fatalf("current after failure = %q", got)
	}
}

func TestBelowMinimum(t *testing.T) {
	for _, tc := range []struct {
		release, minimum string
		want             bool
	}{
		{"0.5.0", "0.6.0", true},
		{"0.9.0", "0.10.0", true},
		{"0.6.0", "0.6.0", false},
		{"0.7.0", "0.6.0", false},
		{"0.5.0", "", false},        // no answer: ignored
		{"0.5.0", "garbage", false}, // unreadable: ignored
	} {
		if got := BelowMinimum(Manifest{Version: tc.release}, tc.minimum); got != tc.want {
			t.Errorf("BelowMinimum(%s, %q) = %v", tc.release, tc.minimum, got)
		}
	}
}
