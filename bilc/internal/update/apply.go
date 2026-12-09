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
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const (
	maxArchive     = 200 << 20 // far above a real release; stops an endless download
	versionTimeout = 10 * time.Second
)

// ErrManaged means a package or app bundle owns this binary, so it's updated with that instead.
var ErrManaged = errors.New("this BILC came with the BILC app; update the app to update BILC")

// Updater replaces the running BILC with the latest signed release (BILC.md, "Updates"). It
// never takes a URL or checksum from the game server: what it installs is decided only by a
// manifest signed with one of Keys.
type Updater struct {
	Client *http.Client
	// ReleasesURL is the GitHub releases page, e.g. https://github.com/OWNER/REPO/releases.
	ReleasesURL string
	// DownloadURL, if set, serves every file directly (BILC_DOWNLOAD_URL, as for install.sh).
	DownloadURL string
	Keys        []ed25519.PublicKey
	// Executable is the binary to replace; GOOS and GOARCH pick its release archive.
	Executable   string
	GOOS, GOARCH string
}

// Latest fetches and verifies the latest release's manifest.
func (u *Updater) Latest(ctx context.Context) (Manifest, error) {
	if len(u.Keys) == 0 {
		return Manifest{}, errors.New("this BILC build has no release signing key, so it can't update itself; re-run install.sh")
	}
	manifest, err := u.get(ctx, u.url("", ManifestName), maxManifest)
	if err != nil {
		return Manifest{}, err
	}
	signature, err := u.get(ctx, u.url("", SignatureName), 1<<10)
	if err != nil {
		return Manifest{}, err
	}
	return Verify(manifest, signature, u.Keys)
}

// Newer reports whether release is newer than current. Unversioned builds are never updated.
func Newer(release Manifest, current string) bool {
	running, ok := parse(current)
	latest, okLatest := parse(release.Version)
	return ok && okLatest && less(running, latest)
}

// BelowMinimum reports whether release is older than minimum, the game server's
// min_supported_version. Signatures and Newer stop a device going backwards; this stops someone
// who controls GitHub's "latest" pointer from holding devices on an old signed release. The server
// can only make an update refuse this way, never choose what is installed. An unreadable minimum
// is ignored.
func BelowMinimum(release Manifest, minimum string) bool {
	got, ok := parse(release.Version)
	floor, okFloor := parse(minimum)
	return ok && okFloor && less(got, floor)
}

// Install downloads release's archive for this platform, checks its SHA-256 against the signed
// manifest, checks the binary inside runs and reports that version, and then puts it in place of
// Executable. If anything fails, Executable is left as it was.
func (u *Updater) Install(ctx context.Context, release Manifest) error {
	if err := managed(u.Executable, u.GOOS); err != nil {
		return err
	}
	asset := AssetName(u.GOOS, u.GOARCH)
	want, ok := release.SHA256[asset]
	if !ok {
		return fmt.Errorf("release %s has no %s", release.Version, asset)
	}
	archive, err := u.get(ctx, u.url(release.Version, asset), maxArchive)
	if err != nil {
		return err
	}
	if sum := sha256.Sum256(archive); hex.EncodeToString(sum[:]) != want {
		return fmt.Errorf("%s doesn't match its signed checksum; nothing was changed", asset)
	}
	binary, err := extract(archive, u.GOOS)
	if err != nil {
		return fmt.Errorf("%s: %w", asset, err)
	}

	dir := filepath.Dir(u.Executable)
	ext := ""
	if u.GOOS == "windows" {
		ext = ".exe" // Windows only runs files named .exe
	}
	tmp, err := os.CreateTemp(dir, ".bilc-new-*"+ext)
	if err != nil {
		if errors.Is(err, fs.ErrPermission) {
			return fmt.Errorf("can't write to %s; update with the account that installed BILC, or re-run install.sh", dir)
		}
		return err
	}
	tmpPath := tmp.Name()
	keep := false
	defer func() {
		if !keep {
			os.Remove(tmpPath)
		}
	}()
	_, err = tmp.Write(binary)
	if closeErr := tmp.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Chmod(tmpPath, 0o755)
	}
	if err != nil {
		return err
	}
	if err := checkVersion(ctx, tmpPath, release.Version); err != nil {
		return err
	}
	if err := replace(tmpPath, u.Executable, u.GOOS); err != nil {
		return err
	}
	keep = true
	return nil
}

// AssetName is the release archive for a platform, as .goreleaser.yaml names it.
func AssetName(goos, goarch string) string {
	if goos == "windows" {
		return fmt.Sprintf("bilc_%s_%s.zip", goos, goarch)
	}
	return fmt.Sprintf("bilc_%s_%s.tar.gz", goos, goarch)
}

// url is where a release file is. The manifest comes from the latest release; the archive from
// the manifest's own tag, so a release published in between can't mix with it.
func (u *Updater) url(version, name string) string {
	if u.DownloadURL != "" {
		return strings.TrimRight(u.DownloadURL, "/") + "/" + name
	}
	base := strings.TrimRight(u.ReleasesURL, "/")
	if version == "" {
		return base + "/latest/download/" + name
	}
	return base + "/download/bilc/v" + version + "/" + name
}

func (u *Updater) get(ctx context.Context, url string, limit int64) ([]byte, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := u.Client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("couldn't download %s: %w", url, err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("couldn't download %s: HTTP %d", url, resp.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return nil, fmt.Errorf("couldn't download %s: %w", url, err)
	}
	if int64(len(body)) > limit {
		return nil, fmt.Errorf("%s is too large", url)
	}
	return body, nil
}

// managed refuses binaries owned by a package manager or an app bundle: replacing them would
// fight apt, or break the bundle's code signature.
func managed(executable, goos string) error {
	slashed := filepath.ToSlash(executable)
	switch {
	case goos == "darwin" && strings.Contains(slashed, ".app/Contents/"),
		goos == "linux" && strings.HasPrefix(slashed, "/usr/") && !strings.HasPrefix(slashed, "/usr/local/"):
		return ErrManaged
	}
	return nil
}

// extract returns the bilc binary from a release archive, which holds only that file.
func extract(archive []byte, goos string) ([]byte, error) {
	if goos == "windows" {
		zr, err := zip.NewReader(bytes.NewReader(archive), int64(len(archive)))
		if err != nil {
			return nil, err
		}
		for _, f := range zr.File {
			if f.Name == "bilc.exe" && f.Mode().IsRegular() {
				r, err := f.Open()
				if err != nil {
					return nil, err
				}
				defer r.Close()
				return readCapped(r)
			}
		}
		return nil, errors.New("no bilc.exe inside")
	}
	gz, err := gzip.NewReader(bytes.NewReader(archive))
	if err != nil {
		return nil, err
	}
	tr := tar.NewReader(gz)
	for {
		h, err := tr.Next()
		if err == io.EOF {
			return nil, errors.New("no bilc inside")
		}
		if err != nil {
			return nil, err
		}
		if h.Name == "bilc" && h.Typeflag == tar.TypeReg {
			return readCapped(tr)
		}
	}
}

func readCapped(r io.Reader) ([]byte, error) {
	b, err := io.ReadAll(io.LimitReader(r, maxArchive+1))
	if err == nil && len(b) > maxArchive {
		err = errors.New("binary too large")
	}
	return b, err
}

// checkVersion runs the new binary once, as install.sh does: it must start on this machine and
// be the version the manifest promised.
func checkVersion(ctx context.Context, path, version string) error {
	ctx, cancel := context.WithTimeout(ctx, versionTimeout)
	defer cancel()
	out, err := exec.CommandContext(ctx, path, "version").Output()
	if err != nil {
		return fmt.Errorf("the downloaded BILC doesn't run on this machine: %w", err)
	}
	if got := strings.TrimSpace(string(out)); got != "bilc "+version {
		return fmt.Errorf("the downloaded BILC reports %q, not bilc %s; nothing was changed", got, version)
	}
	return nil
}

// replace moves next over current. Unix renames over the old file in one step (a running bilc
// keeps the old one open). Windows can't replace a running .exe but can rename it, so the old one
// moves aside to .old first, and comes back if the second rename fails.
func replace(next, current, goos string) error {
	if goos != "windows" {
		return os.Rename(next, current)
	}
	old := current + ".old"
	if err := os.Remove(old); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return fmt.Errorf("couldn't remove %s left by the last update: %w", old, err)
	}
	if err := os.Rename(current, old); err != nil {
		return err
	}
	if err := os.Rename(next, current); err != nil {
		return errors.Join(err, os.Rename(old, current))
	}
	return nil
}
