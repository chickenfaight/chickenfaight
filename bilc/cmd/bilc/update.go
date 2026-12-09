package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"syscall"
	"time"

	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

// Set at release time with -ldflags "-X main.releasesURL=..." for a fork; BILC_DOWNLOAD_URL
// overrides it (for testing a release from a local folder). The signature check applies either way.
var releasesURL = "https://github.com/chickenfaight/chickenfaight/releases"

// updateTimeout covers downloading the archive (about 10 MB) on a slow connection.
const updateTimeout = 5 * time.Minute

func (c *cli) update(args []string) error {
	flags := flag.NewFlagSet("update", flag.ContinueOnError)
	positional, done, err := c.parseFlags(flags, args, `Usage: bilc update

Replace this BILC with the latest release. The release must be signed with a
key built into BILC and match its checksum, or nothing changes. Restart any
running bilc run afterwards.

Flags:
  -h, --help  Show this help`)
	if done || err != nil {
		return err
	}
	if len(positional) != 0 {
		return errors.New("update does not accept arguments")
	}
	if _, ok := update.ParseVersion(version); !ok {
		return fmt.Errorf("this is a development build (%s); rebuild it from source instead", version)
	}
	executable := c.executable
	if executable == "" {
		if executable, err = os.Executable(); err != nil {
			return err
		}
		if executable, err = filepath.EvalSymlinks(executable); err != nil {
			return err
		}
	}
	keys := c.releaseKeys
	if keys == nil {
		keys = update.TrustedKeys()
	}
	u := &update.Updater{
		Client:      http.DefaultClient,
		ReleasesURL: releasesURL,
		DownloadURL: os.Getenv("BILC_DOWNLOAD_URL"),
		Keys:        keys,
		Executable:  executable,
		GOOS:        runtime.GOOS,
		GOARCH:      runtime.GOARCH,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(ctx, updateTimeout)
	defer cancel()

	release, err := u.Latest(ctx)
	if err != nil {
		return err
	}
	if !update.Newer(release, version) {
		fmt.Fprintf(c.stdout, "BILC %s is up to date.\n", version)
		return nil
	}
	if err := c.checkMinimum(ctx, release); err != nil {
		return err
	}
	fmt.Fprintf(c.stderr, "Downloading BILC %s...\n", release.Version)
	if err := u.Install(ctx, release); err != nil {
		return err
	}
	fmt.Fprintf(c.stdout, "Updated BILC %s to %s at %s. Restart bilc run if it's running.\n", version, release.Version, executable)
	return nil
}

// checkMinimum refuses a release older than the server's minimum supported version: GitHub's
// "latest" would then be stale or tampered with. If the server can't be asked, the update goes
// ahead, since an outage mustn't stop players updating, and the signature and newer-only checks
// still apply.
func (c *cli) checkMinimum(ctx context.Context, release update.Manifest) error {
	serverURL := defaultServerURL
	if cfg, _, err := c.loadConfig(); err == nil {
		serverURL = cfg.ServerURL
	}
	ctx, cancel := context.WithTimeout(ctx, updateCheckTimeout)
	defer cancel()
	info, err := update.Check(ctx, http.DefaultClient, serverURL, version)
	if err != nil {
		fmt.Fprintln(c.stderr, "Couldn't ask the server for the minimum supported version; updating anyway.")
		return nil
	}
	if update.BelowMinimum(release, info.Minimum) {
		return fmt.Errorf("the latest release on GitHub (%s) is older than the server's minimum (%s), so it may be stale or tampered with; nothing was changed", release.Version, info.Minimum)
	}
	return nil
}
