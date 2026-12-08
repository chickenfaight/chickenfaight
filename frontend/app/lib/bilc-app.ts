// The BILC app's downloads (BILC.md, "Desktop app"): one file per OS with the bilc CLI inside, straight
// from the latest BILC release. GitHub's latest release is always BILC's (app releases aren't marked latest).
const LATEST = "https://github.com/chickenfaight/chickenfaight/releases/latest/download/";

export type AppPlatform = "linux" | "mac" | "windows";

export const APP_DOWNLOADS: Record<AppPlatform, { label: string; file: string; how: string }> = {
  linux: {
    label: "Ubuntu / Debian",
    file: "bilc-app_linux_amd64.deb",
    how: "Open the .deb to install it (or run sudo apt install ./bilc-app_linux_amd64.deb), then open BILC from your apps.",
  },
  mac: {
    label: "macOS",
    file: "bilc-app_darwin_universal.dmg",
    how: "Open the .dmg and drag BILC into Applications. It’s unsigned: the first time, right-click BILC and choose Open.",
  },
  windows: {
    label: "Windows",
    file: "bilc-app_windows_amd64.exe",
    how: "Just run it. It’s unsigned, so if Windows says it protected your PC, choose More info, then Run anyway.",
  },
};
export const LINUX_BINARY = "bilc-app_linux_amd64";
export const APP_PLATFORMS: AppPlatform[] = ["linux", "mac", "windows"];

export function appDownloadUrl(file: string): string {
  return LATEST + file;
}

// Phones, tablets, and Chromebooks get no guess.
export function detectPlatform(userAgent: string): AppPlatform | null {
  if (/android|iphone|ipad|cros/i.test(userAgent)) return null;
  if (/windows/i.test(userAgent)) return "windows";
  if (/macintosh|mac os x/i.test(userAgent)) return "mac";
  if (/linux|x11/i.test(userAgent)) return "linux";
  return null;
}

// Opens the BILC app on this computer (PROTOCOL.md, "BILC app link"): a pairing code for the
// signed-in account, and that account's device IDs, so a copy already paired to it just comes forward.
export const APP_LINK_SCHEME = "chickenfaight-bilc";

export function appLink(code: string, deviceIds: string[]): string {
  const query = new URLSearchParams({ code });
  if (deviceIds.length) query.set("devices", deviceIds.join(","));
  return `${APP_LINK_SCHEME}://open?${query}`;
}
