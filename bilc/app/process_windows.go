//go:build windows

package main

import (
	"os"
	"os/exec"
	"syscall"
)

// Windows has no SIGINT for another process; bilc run is stopped outright.
func interrupt(process *os.Process) { _ = process.Kill() }

// Without this, every command would flash a console window.
func hideWindow(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}
