//go:build linux

package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

// registerLinks makes chickenfaight-bilc: links open this copy of the app, for the plain binary
// and dev.sh copies. The .deb's own desktop entry registers the installed app, so it's left alone.
func registerLinks() {
	exe, err := os.Executable()
	if err != nil || strings.HasPrefix(exe, "/usr/") {
		return
	}
	data := os.Getenv("XDG_DATA_HOME")
	if data == "" {
		home, err := os.UserHomeDir()
		if err != nil {
			return
		}
		data = filepath.Join(home, ".local", "share")
	}
	dir := filepath.Join(data, "applications")
	const name = "chickenfaight-bilc-link.desktop"
	entry := []byte(desktopEntry(exe, os.Getenv("BILC_APP_INSTANCE"), os.Getenv("BILC_PATH")))
	path := filepath.Join(dir, name)
	if old, err := os.ReadFile(path); err == nil && bytes.Equal(old, entry) {
		return // already registered for this copy
	}
	if os.MkdirAll(dir, 0o755) != nil || os.WriteFile(path, entry, 0o644) != nil {
		return
	}
	_ = exec.Command("xdg-mime", "default", name, "x-scheme-handler/"+linkScheme).Run()
	_ = exec.Command("update-desktop-database", dir).Run()
}

// desktopEntry is a hidden launcher for links; it passes on a dev.sh copy's settings.
func desktopEntry(exe, instance, bilc string) string {
	command := quoteExec(exe) + " %u"
	if instance != "" || bilc != "" {
		env := []string{"env"}
		if instance != "" {
			env = append(env, quoteExec("BILC_APP_INSTANCE="+instance))
		}
		if bilc != "" {
			env = append(env, quoteExec("BILC_PATH="+bilc))
		}
		command = strings.Join(env, " ") + " " + command
	}
	return "[Desktop Entry]\nType=Application\nName=BILC\nNoDisplay=true\n" +
		"Exec=" + command + "\nMimeType=x-scheme-handler/" + linkScheme + ";\n"
}

// quoteExec quotes one argument for a desktop entry's Exec line.
func quoteExec(arg string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range arg {
		if strings.ContainsRune("\"`$\\", r) {
			b.WriteByte('\\')
		}
		if r == '%' {
			b.WriteByte('%')
		}
		b.WriteRune(r)
	}
	b.WriteByte('"')
	return b.String()
}
