"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { displayName, type Lobby } from "../lib/protocol";
import Button from "./button";
import { useSession } from "./providers/session-provider";

export const MAX_CHAT_CHARS = 300;

function chatError(caught: unknown): string {
  if (caught instanceof ApiError && caught.code === "RATE_LIMITED") return "You’re sending messages too fast. Wait a few seconds.";
  if (caught instanceof ApiError && caught.detail) return caught.detail;
  return "Couldn’t send that. Try again.";
}

// The lobby's chat, on the lobby and match screens. Messages are plain text, never HTML or Markdown.
export default function LobbyChat({ lobby, className = "" }: { lobby: Lobby; className?: string }) {
  const { user } = useSession();
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const list = useRef<HTMLOListElement>(null);
  const nearBottom = useRef(true);

  // Follow new messages only while the reader is at the bottom.
  useEffect(() => {
    const element = list.current;
    if (element && nearBottom.current) element.scrollTop = element.scrollHeight;
  }, [lobby.messages.length]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    setError("");
    try {
      await api(`/v1/lobbies/${encodeURIComponent(lobby.id)}/messages`, undefined, "POST", { text });
      setDraft("");
    } catch (caught) {
      setError(chatError(caught));
    } finally {
      setSending(false);
    }
  }

  return <section aria-labelledby="lobby-chat-title" className={`panel flex min-h-0 flex-col p-panel ${className}`}>
    <h2 id="lobby-chat-title" className="text-base font-bold">Chat</h2>
    <ol ref={list} role="log" aria-live="polite" aria-label="Lobby messages"
      onScroll={event => { const el = event.currentTarget; nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}
      className="well mt-3 min-h-40 flex-1 space-y-2.5 overflow-y-auto px-3 py-3">
      {lobby.messages.length === 0 ? <li className="text-sm text-ink-faint">No messages yet.</li>
        : lobby.messages.map(message => <li key={message.id} className="text-sm leading-relaxed">
          <span className={`font-semibold ${message.sender.id === user?.id ? "text-accent-ink" : "text-ink"}`}>{displayName(message.sender)}</span>
          <span className="ml-2 whitespace-pre-wrap wrap-anywhere text-ink-muted">{message.text}</span>
        </li>)}
    </ol>
    <form method="post" onSubmit={send} className="mt-3 flex gap-2">
      <label htmlFor="lobby-chat-input" className="sr-only">Message</label>
      <input id="lobby-chat-input" value={draft} onChange={event => setDraft(event.target.value)} maxLength={MAX_CHAT_CHARS} autoComplete="off"
        aria-describedby={error ? "lobby-chat-error" : undefined} placeholder="Say something"
        className="h-11 min-w-0 flex-1 rounded-control border border-line-strong bg-inset px-3.5 text-sm text-ink placeholder:text-ink-faint focus-ring" />
      <Button type="submit" aria-disabled={!draft.trim() || sending}>Send</Button>
    </form>
    {error && <p id="lobby-chat-error" role="alert" className="mt-2 text-sm text-danger">{error}</p>}
  </section>;
}
