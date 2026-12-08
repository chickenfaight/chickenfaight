#!/usr/bin/env bash
# Builds the BILC app download for this OS into dist/ (BILC.md, "Desktop app"); release CI runs it
# on Linux, macOS, and Windows. Every download is one file with the bilc CLI inside the app:
#   Linux:   bilc-app_linux_amd64.deb (double-click to install) and bilc-app_linux_amd64 (plain binary)
#   macOS:   bilc-app_darwin_universal.dmg (BILC.app, Apple silicon and Intel)
#   Windows: bilc-app_windows_amd64.exe
# Optional env: VERSION (default 0.0.0-dev), BILC_SERVER_URL, BILC_SITE_URL.
set -euo pipefail
umask 022
cd "$(dirname "$0")"

version="${VERSION:-0.0.0-dev}"
cli_flags="-s -w -X main.version=$version"
[ -n "${BILC_SERVER_URL:-}" ] && cli_flags="$cli_flags -X main.defaultServerURL=$BILC_SERVER_URL"
app_flags="-s -w -X main.version=$version"
[ -n "${BILC_SITE_URL:-}" ] && app_flags="$app_flags -X main.siteURL=$BILC_SITE_URL"

rm -rf dist bundled
mkdir -p dist bundled

# build_app ARCH OUT [EXTRA_LDFLAGS]: the CLI for ARCH goes inside the app for ARCH.
build_app() {
  (cd .. && GOARCH="$1" CGO_ENABLED=0 go build -trimpath -ldflags "$cli_flags" -o app/bundled/bilc ./cmd/bilc)
  GOARCH="$1" CGO_ENABLED=1 go build -trimpath -tags bundled -ldflags "$app_flags ${3:-}" -o "$2" .
}

case "$(go env GOOS)" in
linux)
  build_app amd64 dist/bilc-app_linux_amd64
  stage="$(mktemp -d)"
  chmod 755 "$stage"
  install -Dm755 dist/bilc-app_linux_amd64 "$stage/usr/bin/bilc-app"
  install -Dm755 bundled/bilc "$stage/usr/bin/bilc"
  install -Dm644 logo.svg "$stage/usr/share/icons/hicolor/scalable/apps/bilc-app.svg"
  install -d "$stage/usr/share/applications" "$stage/DEBIAN"
  cat > "$stage/usr/share/applications/bilc-app.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=BILC
Comment=Bring your own model to Chicken fAIght
Exec=bilc-app %u
Icon=bilc-app
Terminal=false
Categories=Game;Utility;
MimeType=x-scheme-handler/chickenfaight-bilc;
EOF
  # Debian versions must start with a digit and can't hold "-" without a revision.
  cat > "$stage/DEBIAN/control" <<EOF
Package: bilc-app
Version: ${version//-/\~}
Architecture: amd64
Maintainer: Chicken fAIght <noreply@chickenfaight.invalid>
Depends: libc6, libgl1, libx11-6, libwayland-client0
Section: games
Priority: optional
Description: BILC, the Chicken fAIght BYOM client
 Connects a model running on this computer to the Chicken fAIght BYOM arena.
 Includes the bilc command and a window whose buttons run it.
EOF
  dpkg-deb --root-owner-group --build "$stage" dist/bilc-app_linux_amd64.deb >/dev/null
  rm -rf "$stage"
  ;;
darwin)
  # One app for both kinds of Mac: build each architecture, then join them.
  build_app arm64 dist/bilc-app-arm64
  build_app amd64 dist/bilc-app-amd64
  stage="$(mktemp -d)"
  bundle="$stage/BILC.app/Contents"
  mkdir -p "$bundle/MacOS"
  lipo -create -output "$bundle/MacOS/bilc-app" dist/bilc-app-arm64 dist/bilc-app-amd64
  codesign --force --sign - "$bundle/MacOS/bilc-app" # ad hoc: Apple silicon runs nothing unsigned
  cat > "$bundle/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>bilc-app</string>
  <key>CFBundleIdentifier</key><string>com.chickenfaight.bilc</string>
  <key>CFBundleName</key><string>BILC</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleURLTypes</key><array><dict>
    <key>CFBundleURLName</key><string>com.chickenfaight.bilc.link</string>
    <key>CFBundleURLSchemes</key><array><string>chickenfaight-bilc</string></array>
  </dict></array>
</dict></plist>
EOF
  ln -s /Applications "$stage/Applications" # drag BILC onto it to install
  hdiutil create -quiet -volname BILC -srcfolder "$stage" -format UDZO -ov dist/bilc-app_darwin_universal.dmg
  rm -rf "$stage" dist/bilc-app-arm64 dist/bilc-app-amd64
  ;;
windows)
  build_app amd64 dist/bilc-app_windows_amd64.exe -H=windowsgui # no console window behind the app
  ;;
*)
  echo "No app download for $(go env GOOS)" >&2
  exit 1
  ;;
esac
rm -rf bundled
ls -l dist
