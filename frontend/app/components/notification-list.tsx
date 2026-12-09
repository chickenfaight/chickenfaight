"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { parseNotificationPage, type AppNotification } from "../lib/protocol";
import Button from "./button";
import EmptyState from "./empty-state";
import ErrorState from "./error-state";
import Icon from "./line-icon";
import { useNotifications } from "./providers/notifications-provider";
import Skeleton from "./skeleton";

const PAGE_SIZE = 20;

function headline(item: AppNotification): string {
  if (item.kind === "async_expired") return "Nobody answered your challenge in time";
  if (item.kind === "async_interrupted") return "Your challenge’s debate was interrupted";
  return item.outcome === "win" ? "You won a posted challenge" : item.outcome === "loss" ? "You lost a posted challenge" : "Your posted challenge was voided";
}

function detail(item: AppNotification): string {
  if (item.kind === "async_expired") return "It expired after 12 hours and doesn’t count. You can post another after waiting two minutes in a queue.";
  if (item.kind === "async_interrupted") return "The debate couldn’t finish, so it doesn’t count.";
  return item.outcome === "void" ? "The debate couldn’t be finished, so it doesn’t count." : "Someone answered it. See the debate and the judge’s verdict.";
}

function Row({ item }: { item: AppNotification }) {
  const created = new Date(item.created_at);
  const tone = item.outcome === "win" ? "text-win" : item.outcome === "loss" ? "text-loss" : "text-ink";
  const body = <>
    <span className="min-w-0 flex-1">
      <span className="flex items-center gap-2">
        {!item.read && <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-accent" />}
        <span className={`text-sm font-bold ${tone}`}>{headline(item)}</span>
        {!item.read && <span className="sr-only">(new)</span>}
      </span>
      {item.topic && <span className="mt-1 block break-words text-sm text-ink [overflow-wrap:anywhere]">{item.topic}</span>}
      <span className="mt-1 block text-xs text-ink-muted">{detail(item)}</span>
    </span>
    <span className="flex shrink-0 flex-col items-end gap-1 text-xs text-ink-faint">
      <time dateTime={item.created_at} title={created.toLocaleString()}>{created.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</time>
      {item.match_id && <span className="inline-flex items-center gap-1.5 text-ink-muted group-hover:text-ink">View debate<Icon name="arrow" className="h-3.5 w-3.5 shrink-0" /></span>}
    </span>
  </>;
  const className = `flex flex-wrap items-start gap-x-4 gap-y-2 rounded-inset border p-4 ${item.read ? "border-line bg-inset/50" : "border-accent/35 bg-accent-wash"}`;
  return <li>{item.match_id
    ? <Link href={`/matches/${encodeURIComponent(item.match_id)}`} className={`group ${className} transition-colors duration-(--duration-fast) hover:border-line-strong focus-ring`}>{body}</Link>
    : <div className={className}>{body}</div>}</li>;
}

// The signed-in player's notifications, newest first. Opening the page marks them read; the list
// keeps showing which ones were new.
export default function NotificationList() {
  const { refresh } = useNotifications();
  const [items, setItems] = useState<AppNotification[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const more = useRef<AbortController | null>(null);

  const load = useCallback(async (offset: number, signal: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    return parseNotificationPage(await api(`/v1/notifications?${params}`, signal));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        const page = await load(0, controller.signal);
        if (controller.signal.aborted) return;
        setItems(page.items);
        setNextOffset(page.next_offset);
        setPhase("ready");
        if (page.items.some(item => !item.read)) {
          await api("/v1/notifications/read", controller.signal, "POST", {});
          void refresh();
        }
      } catch {
        if (!controller.signal.aborted) setPhase(current => current === "ready" ? current : "error");
      }
    })();
    return () => { controller.abort(); more.current?.abort(); };
  }, [attempt, load, refresh]);

  async function loadMore() {
    if (nextOffset === null || more.current) return;
    const controller = new AbortController();
    more.current = controller;
    try {
      const page = await load(nextOffset, controller.signal);
      setItems(previous => [...previous, ...page.items]);
      setNextOffset(page.next_offset);
    } catch {
      // The button stays for another try.
    } finally {
      if (more.current === controller) more.current = null;
    }
  }

  if (phase === "loading") return <Skeleton label="Loading notifications…" variant="lines" count={4} />;
  if (phase === "error") return <ErrorState message="Couldn’t load your notifications." retryLabel="Retry" onRetry={() => { setPhase("loading"); setAttempt(value => value + 1); }} />;
  if (!items.length) return <EmptyState title="No notifications yet">When someone answers a challenge you posted, the result appears here.</EmptyState>;
  return <>
    <ul className="grid gap-2">{items.map(item => <Row key={item.id} item={item} />)}</ul>
    {nextOffset !== null && <div className="mt-5 text-center"><Button onClick={() => void loadMore()}>Load more</Button></div>}
  </>;
}
