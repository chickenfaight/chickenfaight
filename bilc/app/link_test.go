package main

import (
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/test"
)

const deviceA = "0f8fad5b-d9cb-469f-a165-70867728950e"

func TestParseLink(t *testing.T) {
	link, ok := parseLink("chickenfaight-bilc://open?code=abcd-efgh&devices=" + strings.ToUpper(deviceA) + "," + deviceA)
	if !ok || link.code != "ABCD-EFGH" || !slices.Equal(link.devices, []string{deviceA, deviceA}) {
		t.Fatalf("got %+v %v", link, ok)
	}
	if link, ok := parseLink("chickenfaight-bilc://open"); !ok || link.code != "" || link.devices != nil {
		t.Fatalf("a bare link just opens the app: %+v %v", link, ok)
	}
	for _, bad := range []string{
		"https://open?code=ABCDEFGH",                         // another scheme
		"chickenfaight-bilc://open?code=short",               // not a code
		"chickenfaight-bilc://open?devices=../../etc/passwd", // not an ID
		"chickenfaight-bilc://open?code=ABCDEFGH&devices=" + strings.Repeat(deviceA+",", maxDevices) + deviceA,
		"chickenfaight-bilc://open?code=ABCDEFGH&x=" + strings.Repeat("a", maxLinkLen),
	} {
		if _, ok := parseLink(bad); ok {
			t.Errorf("accepted %q", bad[:min(len(bad), 80)])
		}
	}
}

func TestLinkArgAndDevice(t *testing.T) {
	if got := linkArg([]string{"-x", "CHICKENFAIGHT-BILC://open"}); got != "CHICKENFAIGHT-BILC://open" {
		t.Fatalf("got %q", got)
	}
	if got := linkArg([]string{"https://example.com"}); got != "" {
		t.Fatalf("got %q", got)
	}
	out := "Version: 1\nPaired:  yes (server accepts this device)\nDevice:  " + deviceA + "\nModel:   x\n"
	if got := parseDevice(out); got != deviceA {
		t.Fatalf("got %q", got)
	}
	if got := parseDevice("Device:  not-an-id\n"); got != "" {
		t.Fatalf("got %q", got)
	}
}

func TestASecondCopyHandsItsLinkToTheFirst(t *testing.T) {
	socket := filepath.Join(t.TempDir(), "bilc-app.sock")
	if forwardLink(socket, "chickenfaight-bilc://open") {
		t.Fatal("nothing is running yet")
	}
	got := make(chan string, 1)
	listener, err := listenForLinks(socket, func(link string) { got <- link })
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	if !forwardLink(socket, "chickenfaight-bilc://open?code=ABCDEFGH") {
		t.Fatal("the running copy didn't answer")
	}
	select {
	case link := <-got:
		if link != "chickenfaight-bilc://open?code=ABCDEFGH" {
			t.Fatalf("got %q", link)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("no link arrived")
	}
}

func TestALinkCodeIsOfferedNeverUsedAlone(t *testing.T) {
	a := test.NewApp()
	defer a.Quit()
	w := a.NewWindow("BILC")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog, bilc: "/usr/bin/bilc"}
	onUI(func() { w.SetContent(u.build(fyne.NewStaticResource("logo.svg", logoSVG))) })

	onUI(func() { u.offerCode("ABCD-EFGH", false, false) })
	if u.codeEntry.Text != "ABCD-EFGH" || !strings.Contains(u.pairing.message.Text, "Press Connect") || u.busy {
		t.Fatalf("an unpaired computer gets the code filled in, waiting for Connect: %q", u.pairing.message.Text)
	}
	onUI(func() { u.codeEntry.SetText(""); u.offerCode("ABCD-EFGH", true, true) })
	if u.codeEntry.Text != "" || !strings.Contains(u.pairing.message.Text, "already connected") {
		t.Fatalf("a computer already on this account keeps its pairing: %q", u.pairing.message.Text)
	}
	onUI(func() { u.offerCode("ABCD-EFGH", true, false) })
	if u.busy || len(w.Canvas().Overlays().List()) != 1 {
		t.Fatal("another account's computer asks before switching")
	}
}
