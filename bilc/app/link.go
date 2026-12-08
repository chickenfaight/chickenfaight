package main

// Links from the website (PROTOCOL.md, "BILC app link"): the site's Open BILC app button opens
// chickenfaight-bilc://open?code=ABCD-EFGH&devices=<id>,<id>. The app registers that scheme for
// itself, and a second copy started by a link hands it to the copy already running and quits.
//
// Any website can send such a link, so nothing here acts on it alone: the code is only filled in,
// and the player presses Connect (or confirms switching accounts) themselves.

import (
	"bufio"
	"context"
	"errors"
	"net"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"fyne.io/fyne/v2/dialog"
)

const (
	linkScheme = "chickenfaight-bilc"
	maxLinkLen = 4096
	maxDevices = 64
)

// appLink is what a link asks for: a pairing code for the player's account (empty to just open the
// app), and that account's device IDs, so a copy already paired to it can tell.
type appLink struct {
	code    string
	devices []string
}

// linkArg returns the link the app was started with, if any (the OS passes it as an argument).
func linkArg(args []string) string {
	for _, arg := range args {
		if strings.HasPrefix(strings.ToLower(arg), linkScheme+":") {
			return arg
		}
	}
	return ""
}

// parseLink accepts only this app's scheme and well-formed values; anything else is ignored.
func parseLink(raw string) (appLink, bool) {
	if len(raw) > maxLinkLen {
		return appLink{}, false
	}
	parsed, err := url.Parse(raw)
	if err != nil || !strings.EqualFold(parsed.Scheme, linkScheme) {
		return appLink{}, false
	}
	query := parsed.Query()
	var link appLink
	if code := query.Get("code"); code != "" {
		if link.code = normalizeCode(code); link.code == "" {
			return appLink{}, false
		}
	}
	if devices := query.Get("devices"); devices != "" {
		for _, id := range strings.Split(devices, ",") {
			if !isUUID(id) || len(link.devices) == maxDevices {
				return appLink{}, false
			}
			link.devices = append(link.devices, strings.ToLower(id))
		}
	}
	return link, true
}

func isUUID(s string) bool {
	if len(s) != 36 {
		return false
	}
	for i, r := range s {
		if i == 8 || i == 13 || i == 18 || i == 23 {
			if r != '-' {
				return false
			}
		} else if !strings.ContainsRune("0123456789abcdefABCDEF", r) {
			return false
		}
	}
	return true
}

// linkSocket is where the running copy listens for links: in this copy's bilc config folder for a
// dev.sh instance, else in the user's config folder. Both are private to the user.
func linkSocket() (string, error) {
	dir := os.Getenv("BILC_CONFIG_DIR")
	if dir == "" {
		base, err := os.UserConfigDir()
		if err != nil {
			return "", err
		}
		dir = filepath.Join(base, "chickenfaight")
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", err
	}
	return filepath.Join(dir, "bilc-app.sock"), nil
}

// forwardLink hands a link (or "" to just come to the front) to a copy that's already running.
// It returns false when no copy answers, so this one should start.
func forwardLink(socket, link string) bool {
	conn, err := net.DialTimeout("unix", socket, time.Second)
	if err != nil {
		return false
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
	_, err = conn.Write([]byte(link + "\n"))
	return err == nil
}

// listenForLinks takes over the socket (removing one left by a copy that crashed) and passes each
// link that arrives to handle, until the listener is closed.
func listenForLinks(socket string, handle func(string)) (net.Listener, error) {
	_ = os.Remove(socket)
	listener, err := net.Listen("unix", socket)
	if err != nil {
		return nil, err
	}
	go func() {
		for {
			conn, err := listener.Accept()
			if err != nil {
				return
			}
			go func() {
				defer conn.Close()
				_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
				line, err := bufio.NewReader(&limitedReader{conn, maxLinkLen + 1}).ReadString('\n')
				if err == nil {
					handle(strings.TrimSpace(line))
				}
			}()
		}
	}()
	return listener, nil
}

type limitedReader struct {
	conn net.Conn
	left int
}

func (r *limitedReader) Read(p []byte) (int, error) {
	if r.left <= 0 {
		return 0, errors.New("link too long")
	}
	p = p[:min(len(p), r.left)]
	n, err := r.conn.Read(p)
	r.left -= n
	return n, err
}

// openLink brings the window forward and, if the link carries a code, offers it for pairing.
func (u *ui) openLink(raw string) {
	u.window.RequestFocus()
	link, ok := parseLink(raw)
	if !ok || link.code == "" || u.run.bilc == "" {
		return
	}
	u.refreshing.Add(1)
	go func() {
		defer u.refreshing.Done()
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		out, _ := u.run.quiet(ctx, u.run.bilc, "status")
		paired, _ := parseStatus(out)
		mine := slices.Contains(link.devices, strings.ToLower(parseDevice(out)))
		onUI(func() { u.offerCode(link.code, paired, mine) })
	}()
}

func (u *ui) offerCode(code string, paired, mine bool) {
	switch {
	case paired && mine:
		u.pairing.say("This computer is already connected to the account you're signed in to on the website.", good)
	case !paired:
		u.codeEntry.SetText(code)
		u.pairing.say("The website sent a code for the account you're signed in to there. Press Connect to link this computer. "+
			"Only do this if you just pressed Open BILC app on the website.", info)
	default:
		dialog.ShowConfirm("Switch accounts?",
			"This computer is connected to a different Chicken fAIght account than the one you're signed in to on the website. "+
				"Connect it to that account instead? It will stop playing for the other one. "+
				"Only do this if you just pressed Open BILC app on the website.",
			func(ok bool) {
				if ok {
					u.switchAccount(code)
				}
			}, u.window)
	}
}

// switchAccount disconnects from the current account, then connects with the website's code.
func (u *ui) switchAccount(code string) {
	u.restartPlay = false
	u.run.stop()
	u.do(u.pairing, func(ctx context.Context) error {
		if out, err := u.run.run(ctx, u.run.bilc, "unpair"); err != nil {
			return errors.New(friendly(out, "Couldn't disconnect from the other account."))
		}
		args := []string{"pair", code}
		if server := u.app.Preferences().String("server"); server != "" {
			args = append(args, "--server", server)
		}
		if out, err := u.run.run(ctx, u.run.bilc, args...); err != nil {
			return errors.New(friendly(out, "Disconnected, but couldn't connect to the new account. Press Open BILC app on the website again."))
		}
		onUI(func() { u.pairing.say("Connected to the account you're signed in to on the website.", good) })
		return nil
	})
}

// parseDevice reads this computer's device ID from `bilc status` ("Device:  <id>"), if it's paired.
func parseDevice(out string) string {
	for _, line := range strings.Split(out, "\n") {
		if rest, ok := strings.CutPrefix(line, "Device:"); ok {
			if id := strings.TrimSpace(rest); isUUID(id) {
				return id
			}
		}
	}
	return ""
}
