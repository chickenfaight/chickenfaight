"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import { SIDE_LABEL, SIDE_TEXT } from "../lib/matches";
import { parseOwnAsyncChallenge, type AsyncChallenge } from "../lib/protocol";
import Button from "./button";
import { useSession } from "./providers/session-provider";

// The player's posted asynchronous challenge, if any: what it is, when it expires, and Withdraw.
export default function AsyncChallengeCard() {
  const { status } = useSession();
  const [challenge, setChallenge] = useState<AsyncChallenge | null>(null);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const own = parseOwnAsyncChallenge(await api("/v1/match/async", signal));
      if (!signal?.aborted) setChallenge(own);
    } catch {
      // Not shown until it loads; nothing else depends on it.
    }
  }, []);

  useEffect(() => {
    if (status !== "in") return;
    const controller = new AbortController();
    // Loads now, then again while the lobby is open: it can be answered or expire meanwhile.
    let timer = setTimeout(function tick() {
      if (document.visibilityState === "visible") void load(controller.signal);
      timer = setTimeout(tick, 30000);
    }, 0);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [status, load]);

  async function withdraw() {
    if (withdrawing) return;
    setWithdrawing(true);
    setError("");
    try {
      await api("/v1/match/async", undefined, "DELETE");
      setChallenge(null);
    } catch (failure) {
      setError(failure instanceof ApiError && failure.code === "ASYNC_IN_PLAY" ? failure.detail ?? "Someone is answering it right now."
        : "Couldn’t withdraw your challenge. Try again.");
      void load();
    } finally {
      setWithdrawing(false);
    }
  }

  if (!challenge) return null;
  const expires = new Date(challenge.expires_at);
  return <section aria-labelledby="posted-challenge-title" className="panel mt-stack p-panel">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id="posted-challenge-title" className="text-base font-bold">Your posted challenge</h2>
      <span className="text-xs font-semibold text-accent-ink">{challenge.status === "in_play" ? "Being answered now" : "Waiting for an opponent"}</span>
    </div>
    <p className="mt-3 break-words text-lg font-semibold leading-snug">{challenge.topic?.topic ?? "Topic removed"}</p>
    <p className="mt-1 text-sm text-ink-muted">
      <span className={`font-semibold ${SIDE_TEXT[challenge.side]}`}>{SIDE_LABEL[challenge.side]}</span>
      {challenge.model_display_name && <> · {challenge.model_display_name}</>}
      {" · "}expires <time dateTime={challenge.expires_at}>{expires.toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}</time>
    </p>
    <p className="mt-3 text-xs leading-relaxed text-ink-faint">The result will arrive in your notifications. You can keep playing live debates meanwhile.</p>
    {challenge.status === "waiting" && <Button size="sm" className="mt-4" aria-disabled={withdrawing} onClick={() => void withdraw()}>{withdrawing ? "Withdrawing…" : "Withdraw challenge"}</Button>}
    {error && <p role="alert" className="mt-3 text-xs text-danger">{error}</p>}
  </section>;
}
