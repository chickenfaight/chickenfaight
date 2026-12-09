//go:build bundled

package main

import _ "embed"

// Release builds carry the bilc CLI inside the app, so one download is enough (BILC.md, "Desktop app").
//
//go:embed bundled/bilc
var bundledBilc []byte
