package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
)

// Everything the app does is a `bilc` or `ollama` command (BILC.md, "Desktop app"); it shows each
// one and its output in the log, so players always see what's running.

// commonDirs are where installers put bilc and ollama. macOS apps start with a minimal PATH, so
// these are added to it.
func commonDirs() []string {
	home, _ := os.UserHomeDir()
	dirs := []string{filepath.Join(home, ".local", "bin"), filepath.Join(home, "go", "bin"), "/usr/local/bin", "/opt/homebrew/bin"}
	if runtime.GOOS == "windows" {
		local := os.Getenv("LOCALAPPDATA")
		dirs = []string{filepath.Join(local, "Programs", "Ollama"), filepath.Join(home, "go", "bin")}
	}
	return dirs
}

func extendPath() {
	path := os.Getenv("PATH")
	for _, dir := range commonDirs() {
		if !strings.Contains(string(os.PathListSeparator)+path+string(os.PathListSeparator), string(os.PathListSeparator)+dir+string(os.PathListSeparator)) {
			path += string(os.PathListSeparator) + dir
		}
	}
	_ = os.Setenv("PATH", path)
}

func bilcName() string {
	if runtime.GOOS == "windows" {
		return "bilc.exe"
	}
	return "bilc"
}

// findBilc prefers $BILC_PATH, then a bilc next to this app, then PATH, then the copy bundled
// inside release builds, which it unpacks to bundledBilcPath.
func findBilc() string {
	if path := os.Getenv("BILC_PATH"); path != "" {
		return path
	}
	if self, err := os.Executable(); err == nil {
		sibling := filepath.Join(filepath.Dir(self), bilcName())
		if _, err := os.Stat(sibling); err == nil {
			return sibling
		}
	}
	if path, err := exec.LookPath("bilc"); err == nil {
		return path
	}
	if len(bundledBilc) == 0 {
		return ""
	}
	path := bundledBilcPath()
	if err := unpack(path, bundledBilc); err != nil {
		return ""
	}
	return path
}

// bundledBilcPath is where install.sh puts bilc (~/.local/bin), or a per-user folder on Windows.
func bundledBilcPath() string {
	if runtime.GOOS == "windows" {
		return filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs", "bilc", bilcName())
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".local", "bin", bilcName())
}

// unpack writes data to path unless it's already there, through a temporary file so a half-written
// bilc never runs.
func unpack(path string, data []byte) error {
	if existing, err := os.ReadFile(path); err == nil && string(existing) == string(data) {
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	temp, err := os.CreateTemp(filepath.Dir(path), ".bilc-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	if _, err := temp.Write(data); err != nil {
		temp.Close()
		return err
	}
	if err := temp.Chmod(0o755); err != nil && runtime.GOOS != "windows" {
		temp.Close()
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Rename(temp.Name(), path)
}

// runner runs one command at a time (plus `bilc run`, which keeps going) and streams output to log.
type runner struct {
	log  func(string)
	bilc string

	mu      sync.Mutex
	serving *exec.Cmd
}

func display(name string, args []string) string {
	shown := []string{filepath.Base(name)}
	for _, arg := range args {
		if strings.ContainsAny(arg, " \t") {
			arg = fmt.Sprintf("%q", arg)
		}
		shown = append(shown, arg)
	}
	return strings.Join(shown, " ")
}

// run runs a command to completion, logging it and its output.
func (r *runner) run(ctx context.Context, name string, args ...string) (string, error) {
	return r.watch(ctx, nil, name, args...)
}

// watch is run that also hands each output line to onLine (if set), for progress and status.
func (r *runner) watch(ctx context.Context, onLine func(string), name string, args ...string) (string, error) {
	r.log("$ " + display(name, args))
	cmd := exec.CommandContext(ctx, name, args...)
	var output strings.Builder
	err := r.stream(cmd, func(line string) {
		output.WriteString(line + "\n")
		r.log(line)
		if onLine != nil {
			onLine(line)
		}
	})
	if err != nil {
		r.log(fmt.Sprintf("(failed: %v)", err))
	}
	return output.String(), err
}

// quiet runs a command for its output only, without logging; for status checks.
func (r *runner) quiet(ctx context.Context, name string, args ...string) (string, error) {
	out, err := exec.CommandContext(ctx, name, args...).CombinedOutput()
	return string(out), err
}

func (r *runner) stream(cmd *exec.Cmd, line func(string)) error {
	reader, writer := io.Pipe()
	cmd.Stdout, cmd.Stderr = writer, writer
	hideWindow(cmd)
	if err := cmd.Start(); err != nil {
		writer.Close()
		return err
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		scanner := bufio.NewScanner(reader)
		scanner.Buffer(make([]byte, 64*1024), 1024*1024)
		// Ollama redraws its progress bar with carriage returns; show each redraw as a line.
		scanner.Split(scanLinesOrReturns)
		for scanner.Scan() {
			if text := strings.TrimSpace(stripANSI(scanner.Text())); text != "" {
				line(text)
			}
		}
		_, _ = io.Copy(io.Discard, reader)
	}()
	err := cmd.Wait()
	writer.Close()
	<-done
	return err
}

// serve starts `bilc run`, hands each output line to onLine, and returns once it exits.
func (r *runner) serve(onLine func(string)) error {
	cmd := exec.Command(r.bilc, "run")
	r.mu.Lock()
	if r.serving != nil {
		r.mu.Unlock()
		return errors.New("already running")
	}
	r.serving = cmd
	r.mu.Unlock()
	defer func() {
		r.mu.Lock()
		r.serving = nil
		r.mu.Unlock()
	}()
	r.log("$ " + display(r.bilc, []string{"run"}))
	err := r.stream(cmd, func(line string) {
		r.log(line)
		onLine(line)
	})
	if err != nil {
		r.log(fmt.Sprintf("(stopped: %v)", err))
	} else {
		r.log("(stopped)")
	}
	return err
}

// stop asks `bilc run` to shut down as Ctrl-C would, so it disconnects cleanly.
func (r *runner) stop() {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.serving != nil && r.serving.Process != nil {
		interrupt(r.serving.Process)
	}
}

func scanLinesOrReturns(data []byte, atEOF bool) (int, []byte, error) {
	for i, b := range data {
		if b == '\n' || b == '\r' {
			return i + 1, data[:i], nil
		}
	}
	if atEOF && len(data) > 0 {
		return len(data), data, nil
	}
	return 0, nil, nil
}

// stripANSI drops terminal escape sequences (colors, cursor moves) from command output.
func stripANSI(s string) string {
	var out strings.Builder
	for i := 0; i < len(s); i++ {
		if s[i] == 0x1b && i+1 < len(s) && s[i+1] == '[' {
			i += 2
			for i < len(s) && (s[i] < '@' || s[i] > '~') {
				i++
			}
			continue
		}
		out.WriteByte(s[i])
	}
	return out.String()
}

// openTerminal runs a shell command in a new terminal window, for installers that ask for a
// password. It returns an error if no terminal could be found.
func openTerminal(title, command string) error {
	switch runtime.GOOS {
	case "windows":
		return exec.Command("cmd", "/c", "start", title, "cmd", "/k", command).Start()
	case "darwin":
		script := fmt.Sprintf(`tell application "Terminal" to do script %q`, command)
		return exec.Command("osascript", "-e", script, "-e", `tell application "Terminal" to activate`).Start()
	}
	held := command + `; echo; printf "Done. Press Enter to close this window. "; read _`
	for _, terminal := range [][]string{
		{"x-terminal-emulator", "-e", "sh", "-c", held},
		{"gnome-terminal", "--", "sh", "-c", held},
		{"konsole", "-e", "sh", "-c", held},
		{"xfce4-terminal", "-x", "sh", "-c", held},
		{"xterm", "-e", "sh", "-c", held},
	} {
		if _, err := exec.LookPath(terminal[0]); err == nil {
			return exec.Command(terminal[0], terminal[1:]...).Start()
		}
	}
	return errors.New("no terminal found")
}
