//go:build !linux && !windows

package main

// On macOS the app bundle's Info.plist registers links (package.sh).
func registerLinks() {}
