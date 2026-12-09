"use client";

import { useSocial } from "./providers/social-provider";

// "Online" beside a friend while they have the site open, live from the social socket; `initial` is
// what the friends list said when the page loaded. Said in words, never as a status dot.
export default function FriendPresence({ userId, initial }: { userId: string; initial: boolean }) {
  const { connected, isOnline } = useSocial();
  const online = connected ? isOnline(userId) : initial;
  return online ? <span className="block text-xs font-semibold text-win">Online</span> : null;
}
