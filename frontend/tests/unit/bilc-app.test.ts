import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node executes TypeScript directly.
import { APP_DOWNLOADS, appDownloadUrl, detectPlatform } from "../../app/lib/bilc-app.ts";

test("the app download matches the visitor's computer", () => {
  assert.equal(detectPlatform("Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"), "linux");
  assert.equal(detectPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"), "mac");
  assert.equal(detectPlatform("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"), "windows");
  for (const phone of ["Mozilla/5.0 (Linux; Android 15) Mobile", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", "Mozilla/5.0 (X11; CrOS x86_64 16000.0.0)"]) {
    assert.equal(detectPlatform(phone), null);
  }
});

test("downloads are the release's files, never a page or source archive", () => {
  for (const { file } of Object.values(APP_DOWNLOADS) as { file: string }[]) {
    assert.match(appDownloadUrl(file), /^https:\/\/github\.com\/[^/]+\/[^/]+\/releases\/latest\/download\/bilc-app_\w+\.(deb|dmg|exe)$/);
  }
});
