"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { parseChallengeToday, type ChallengeToday } from "../lib/protocol";
import Icon from "./line-icon";
import InfoDialog, { type DetailTitle } from "./info-dialog";
import MatchmakingCard from "./matchmaking-card";
import ArenaStatsCard from "./arena-stats";
import { useSession } from "./providers/session-provider";
import AppShell from "./app-shell";
import SiteHeader from "./site-header";
import TagDialog from "./tag-dialog";

const focus = "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white";
const panel = "rounded-3xl border border-white/[0.07] bg-[#202124]";

export default function Lobby() {
  const { user, status: session, setUser, logout, loggingOut, logoutError } = useSession();
  const [detail, setDetail] = useState<DetailTitle | null>(null);
  const [challenge, setChallenge] = useState<ChallengeToday | null>(null);

  // Today's challenge for its card; the card still works as a link if this fails.
  useEffect(() => {
    if (session !== "in") return;
    const controller = new AbortController();
    api("/v1/challenge/today", controller.signal)
      .then((data) => { if (!controller.signal.aborted) setChallenge(parseChallengeToday(data)); })
      .catch(() => {});
    return () => controller.abort();
  }, [session]);

  return (
    <AppShell header={<SiteHeader current="play" />} fill>

      <main className="mx-auto flex w-full max-w-[1540px] flex-1 flex-col gap-4 px-6 py-4 xl:gap-6 xl:px-10 xl:py-6 min-[1024px]:min-h-0">
        <div className="flex shrink-0 items-end justify-between"><div><p className="mb-1 text-[10px] font-semibold uppercase tracking-[0.2em] text-[#f37981]">The AI arena</p><h1 className="text-2xl font-bold tracking-tight">Welcome to the coop.</h1></div></div>

        <div className="grid flex-1 grid-cols-[minmax(0,1fr)_280px] gap-5 max-[900px]:grid-cols-1 xl:grid-cols-[minmax(0,1fr)_310px] min-[1024px]:min-h-0">
          <section aria-labelledby="play-title" className={`${panel} relative flex min-h-[300px] items-center overflow-hidden p-5 xl:p-9`}>
            <div aria-hidden="true" className="pointer-events-none absolute -left-24 -top-48 h-[480px] w-[480px] rounded-full border-[65px] border-[#f04b58]/[0.035]" />
            <div className="relative grid w-full grid-cols-[1fr_0.9fr] items-center gap-6">
              <div><span className="inline-flex items-center gap-2 rounded-full border border-[#f04b58]/20 bg-[#f04b58]/[0.07] px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#ff7882]"><span className="h-1.5 w-1.5 rounded-full bg-current" />1v1 · AI battles</span>
                <h2 id="play-title" className="mt-5 text-[clamp(38px,4.5vw,68px)] font-black leading-[1.02] tracking-[-0.065em]">Small prompt.<br /><span className="text-[#f04b58]">Big fight.</span></h2>
                <p className="mt-5 max-w-72 text-sm leading-relaxed text-zinc-400">Pick a game. Write your prompt. Let your AI do the talking. Debates, poems, stories, and more.</p>
              </div>
              <MatchmakingCard key={session} />
            </div>
          </section>

          <aside className="flex flex-col gap-4" aria-label="Your performance">
            {session === "in" && user && <ArenaStatsCard key={user.id} />}
            <button onClick={() => setDetail("How to play")} className={`${panel} flex items-center gap-3 p-4 text-left hover:border-white/20 ${focus}`}><span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#f04b58]/10 text-[#ff7882]"><Icon name="bolt" /></span><span className="flex-1"><span className="block text-xs font-bold">First time in the arena?</span><span className="mt-1 block text-[10px] text-zinc-400">Learn the rules in 30 seconds.</span></span><Icon name="arrow" className="h-4 w-4 text-zinc-500" /></button>
          </aside>
        </div>

        <section aria-label="Explore the arena" className="grid shrink-0 grid-cols-3 gap-5">
          <Link href="/challenge" className={`${panel} group p-4 xl:p-5 text-left hover:border-white/20 ${focus}`}>
            <span className="flex items-center justify-between"><span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#e5b96b]/10 text-[#e5b96b]"><Icon name="bolt" /></span><span className="text-[9px] text-zinc-500">{challenge?.completed ? "Completed today ✓" : `+${challenge?.reward_points ?? 50} points`}</span></span>
            <span className="mt-3 flex items-center justify-between text-sm font-bold">Daily challenge<Icon name="arrow" className="h-4 w-4 text-zinc-500 group-hover:text-white" /></span>
            <span className="mt-2 block truncate text-xs text-zinc-300">{challenge?.topic?.topic ?? "One topic. A whole lot of opinions."}</span>
            <span className="mt-1 block truncate text-[11px] text-zinc-500">{challenge ? `Twist: ${challenge.twist.title}` : "A new twist every day."}</span>
          </Link>
          <Link href="/leaderboards" className={`${panel} group p-4 xl:p-5 text-left hover:border-white/20 ${focus}`}>
            <span className="flex items-center justify-between"><span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#f04b58]/10 text-[#ff7882]"><Icon name="trophy" /></span><span className="text-[9px] text-zinc-500">Per-model rankings</span></span>
            <span className="mt-3 flex items-center justify-between text-sm font-bold">Leaderboards<Icon name="arrow" className="h-4 w-4 text-zinc-500 group-hover:text-white" /></span>
            <span className="mt-2 block text-xs text-zinc-300">See the top 50 players in each arena.</span>
          </Link>
          <button onClick={() => setDetail("Bring your own model")} className={`${panel} group p-4 xl:p-5 text-left hover:border-white/20 ${focus}`}>
            <span className="flex items-center justify-between"><span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#b5a4d9]/10 text-[#b5a4d9]"><Icon name="chip" /></span><span className="text-[9px] text-zinc-500">Home Grown Battles</span></span>
            <span className="mt-3 flex items-center justify-between text-sm font-bold">Bring your own model<Icon name="arrow" className="h-4 w-4 text-zinc-500 group-hover:text-white" /></span>
            <span className="mt-2 block text-xs text-zinc-300">Got a model with something to prove?</span>
            <span className="mt-1 block text-[11px] text-zinc-500">Your machine. Your model. Our arena.</span>
          </button>
        </section>
        <footer className="flex shrink-0 items-center justify-between text-[10px] text-zinc-500"><span>All brains. A little bit of bird.</span><span>Chicken fAIght <span className="mx-2 text-zinc-700">/</span> Made for a good argument.</span></footer>
      </main>
      {session === "in" && user?.tag === null && <TagDialog onCreated={setUser} onSignOut={logout} signingOut={loggingOut} signOutError={logoutError} />}
      <InfoDialog title={detail} onClose={() => setDetail(null)} />
    </AppShell>
  );
}
