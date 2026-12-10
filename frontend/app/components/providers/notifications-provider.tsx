"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../lib/api";
import { parseUnreadCount } from "../../lib/protocol";
import { useSession } from "./session-provider";

const POLL_MS = 30000;

type Notifications = {
  unread: number; // unread notifications for the signed-in player
  refresh: () => Promise<void>; // re-counts now, e.g. after marking them read
};

const NotificationsContext = createContext<Notifications | null>(null);

// The unread notification count, shared by the navigation and the notifications page.
export default function NotificationsProvider({ children }: { children: React.ReactNode }) {
  const { status } = useSession();
  const [unread, setUnread] = useState(0);
  const latest = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    latest.current?.abort();
    const controller = new AbortController();
    latest.current = controller;
    try {
      const count = parseUnreadCount(await api("/v1/notifications/unread-count", controller.signal));
      if (!controller.signal.aborted) setUnread(count);
    } catch {
      // Keep the last count; the next poll tries again.
    }
  }, []);

  useEffect(() => {
    if (status !== "in") return;
    const visibleRefresh = () => { if (document.visibilityState === "visible") void refresh(); };
    let timer = setTimeout(function tick() {
      visibleRefresh();
      timer = setTimeout(tick, POLL_MS);
    }, 0);
    document.addEventListener("visibilitychange", visibleRefresh);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibleRefresh);
      latest.current?.abort();
    };
  }, [status, refresh]);

  const value = useMemo(() => ({ unread: status === "in" ? unread : 0, refresh }), [status, unread, refresh]);
  return <NotificationsContext.Provider value={value}>{children}</NotificationsContext.Provider>;
}

export function useNotifications(): Notifications {
  const value = useContext(NotificationsContext);
  if (!value) throw new Error("useNotifications must be used inside NotificationsProvider");
  return value;
}
