//go:build !windows

package main

import (
	"os"
	"os/exec"
	"syscall"
)

func interrupt(process *os.Process) { _ = process.Signal(syscall.SIGINT) }

func hideWindow(*exec.Cmd) {}
