//go:build windows

package main

import (
	"os"
	"os/exec"
)

// registerLinks makes chickenfaight-bilc: links open this app, for this Windows user only.
func registerLinks() {
	exe, err := os.Executable()
	if err != nil {
		return
	}
	key := `HKCU\Software\Classes\` + linkScheme
	for _, args := range [][]string{
		{"add", key, "/ve", "/d", "URL:BILC", "/f"},
		{"add", key, "/v", "URL Protocol", "/d", "", "/f"},
		{"add", key + `\shell\open\command`, "/ve", "/d", `"` + exe + `" "%1"`, "/f"},
	} {
		cmd := exec.Command("reg", args...)
		hideWindow(cmd)
		if cmd.Run() != nil {
			return
		}
	}
}
