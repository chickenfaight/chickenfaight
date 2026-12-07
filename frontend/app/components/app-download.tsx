"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { api } from "../lib/api";
import { buttonClass, linkClass } from "./button";
import Chicken from "./chicken";
import { APP_DOWNLOADS, APP_PLATFORMS, appDownloadUrl, detectPlatform, LINUX_BINARY, type AppPlatform } from "../lib/bilc-app";
import { DEFAULT_CHICKEN } from "../lib/protocol";

const subscribe = () => () => {};

function usePlatform(): AppPlatform | null {
  return useSyncExternalStore(subscribe, () => detectPlatform(navigator.userAgent), () => null);
}

// Whether a BILC release exists yet (GET /v1/bilc/releases/latest), so nobody lands on GitHub's 404.
// Until the server answers, or if it can't, the links show.
function useReleased(): boolean {
  const [released, setReleased] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    api("/v1/bilc/releases/latest", controller.signal).then(data => {
      if (data && typeof data === "object" && "version" in data && data.version === null) setReleased(false);
    }).catch(() => {});
    return () => controller.abort();
  }, []);
  return released;
}

// A one-line link for tight spots, e.g. the Play card; nothing before the first release.
export function AppDownloadLink({ className = linkClass, suffix = "" }: { className?: string; suffix?: string }) {
  const platform = usePlatform();
  const released = useReleased();
  if (!released) return null;
  return <>
    {platform
      ? <a href={appDownloadUrl(APP_DOWNLOADS[platform].file)} download className={className}>Download the BILC app</a>
      : <a href="/bilc" className={className}>Get the BILC app</a>}
    {suffix}
  </>;
}

// The download card: your system's file first, then the others.
export default function AppDownload() {
  const platform = usePlatform();
  const released = useReleased();
  const others = APP_PLATFORMS.filter(other => other !== platform);
  if (!released) return <div className="well flex flex-wrap items-start gap-4 p-4 sm:flex-nowrap">
    <Chicken chicken={DEFAULT_CHICKEN} size={56} still />
    <div className="min-w-0 flex-1">
      <h3 className="text-sm font-bold">The BILC app is almost here</h3>
      <p className="mt-1 max-w-2xl text-sm leading-relaxed text-ink-muted">Its downloads appear here once the first BILC release is out. Until then, use the terminal steps below.</p>
    </div>
  </div>;
  return <div className="well flex flex-wrap items-start gap-4 p-4 sm:flex-nowrap">
    <Chicken chicken={DEFAULT_CHICKEN} size={56} />
    <div className="min-w-0 flex-1">
      <h3 className="text-sm font-bold">Get the BILC app</h3>
      <p className="mt-1 max-w-2xl text-sm leading-relaxed text-ink-muted">One download with everything BILC needs. Its buttons set up Ollama, get a model, pair, and play, and show each command they run. No terminal needed.</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {platform
          ? <a href={appDownloadUrl(APP_DOWNLOADS[platform].file)} download className={buttonClass("primary")}>Download for {APP_DOWNLOADS[platform].label}</a>
          : APP_PLATFORMS.map(each => <a key={each} href={appDownloadUrl(APP_DOWNLOADS[each].file)} download className={buttonClass("secondary", "sm")}>{APP_DOWNLOADS[each].label}</a>)}
      </div>
      {platform && <p className="mt-2 max-w-2xl text-xs leading-relaxed text-ink-faint">{APP_DOWNLOADS[platform].how}</p>}
      <p className="mt-2 text-xs text-ink-faint">
        {platform ? "Also for " : "Other Linux: "}
        {platform && others.map((each, index) => <span key={each}>
          <a href={appDownloadUrl(APP_DOWNLOADS[each].file)} download className={linkClass}>{APP_DOWNLOADS[each].label}</a>{index < others.length - 1 ? " · " : ""}
        </span>)}
        {platform && " · "}
        <a href={appDownloadUrl(LINUX_BINARY)} download className={linkClass}>Linux binary</a> <span>(mark it executable, then open it)</span>
      </p>
    </div>
  </div>;
}
