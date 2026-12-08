//go:build linux

package main

import (
	"strings"
	"testing"
)

func TestDesktopEntryQuotesItsCommand(t *testing.T) {
	entry := desktopEntry(`/home/a b/bilc-app`, "A", `/tmp/$x/bilc`)
	want := `Exec=env "BILC_APP_INSTANCE=A" "BILC_PATH=/tmp/\$x/bilc" "/home/a b/bilc-app" %u`
	if !strings.Contains(entry, want+"\n") || !strings.Contains(entry, "MimeType=x-scheme-handler/chickenfaight-bilc;") {
		t.Fatalf("got %s", entry)
	}
}
