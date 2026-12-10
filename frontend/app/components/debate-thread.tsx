"use client";

// The debate as a text thread: each round's two messages as chat bubbles beside each side's chicken.
// While models write, only progress shows (a pecking chicken and a meter, never text); a revealed round
// types itself out, Pro first, then "…" until the next round or the judge. New messages scroll to the
// middle of the screen. Model output is untrusted: plain text only.
import { useEffect, useRef, useState } from "react";
import { SIDE_LABEL, SIDE_TEXT } from "../lib/matches";
import { DEFAULT_GAME, formatSideLabel, type Chicken as Look, type Round, type Side } from "../lib/protocol";
import Chicken, { robotChicken } from "./chicken";
import type { Progress } from "./providers/match-provider";

export const TURN_LIMIT = 160;
export const ROUND_TITLE: Record<Round, string> = { opening: "Opening statements", rebuttal: "Responses" };
const GAME_ROUND_TITLES: Record<string, Record<Round, string>> = {
  Debate: ROUND_TITLE,
  Poem: { opening: "Opening poems", rebuttal: "Follow-up poems" },
  "Historical Event Description": { opening: "Opening descriptions", rebuttal: "Follow-up descriptions" },
  "Short Story": { opening: "Opening stories", rebuttal: "Follow-up stories" },
  "Movie Summary": { opening: "Opening summaries", rebuttal: "Follow-up summaries" },
};
export function getRoundTitle(round: Round, game: string = DEFAULT_GAME): string {
  return (GAME_ROUND_TITLES[game] ?? ROUND_TITLE)[round];
}
function sideBadge(side: Side, game: string): string {
  return game === DEFAULT_GAME ? SIDE_LABEL[side] : formatSideLabel(side, game);
}
// Keep in step with the engine's TYPE_CHARS_PER_SECOND and SPEAKER_GAP_SECONDS: it times the pause from them.
const TYPE_CHARS_PER_MS = 0.025; // about 6.4 s for a full 160-character message
const PECK_GAP_MS = 300;

// `chicken` null draws a robot (a cloud model) in a color from `seed`; undefined draws no chicken.
export type ThreadPlayer = { side: Side; name: string; you: boolean; chicken: Look | null | undefined; seed: string };
export type ThreadRound = { round: Round; turns: Record<Side, string> | null; progress?: Record<Side, Progress> };

function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return reduced;
}

// A peck per burst of progress, spaced so each one finishes before the next starts.
function usePeck(ticks: number) {
  const [peck, setPeck] = useState(0);
  const last = useRef(0);
  useEffect(() => {
    if (!ticks) return;
    const wait = Math.max(0, last.current + PECK_GAP_MS - Date.now());
    const timer = setTimeout(() => { last.current = Date.now(); setPeck(value => value + 1); }, wait);
    return () => clearTimeout(timer);
  }, [ticks]);
  return peck;
}

function Avatar({ player, peck = 0, size = 40 }: { player: ThreadPlayer; peck?: number; size?: number }) {
  if (player.chicken === undefined) return null;
  return <Chicken chicken={player.chicken ?? robotChicken(player.seed)} robot={player.chicken === null} peck={peck} size={size} />;
}

function Writing({ player, progress, game }: { player: ThreadPlayer; progress: Progress; game: string }) {
  const peck = usePeck(progress.done ? 0 : progress.ticks);
  const share = Math.min(1, progress.chars / TURN_LIMIT);
  return <li className={`flex items-center gap-3 ${player.you ? "" : "flex-row-reverse text-right"}`}>
    <Avatar player={player} peck={peck} size={48} />
    <div className="min-w-0 flex-1">
      <p className="wrap-anywhere text-sm font-semibold">{player.name} <span className={`text-xs ${SIDE_TEXT[player.side]}`}>{sideBadge(player.side, game)}</span></p>
      <p className="text-sm text-ink-muted">{progress.done ? "Done. Waiting to reveal…" : progress.chars ? "Writing…" : "Thinking…"}</p>
      <div aria-hidden="true" className={`mt-1.5 h-1.5 w-full max-w-56 overflow-hidden rounded-full bg-inset ${player.you ? "" : "ml-auto"}`}>
        <div className={`h-full rounded-full transition-[width] duration-(--duration-fast) ${player.side === "pro" ? "bg-side-pro" : "bg-side-con"}`} style={{ width: `${progress.done ? 100 : share * 100}%` }} />
      </div>
    </div>
  </li>;
}

// Milliseconds since a round was revealed, ticking each frame until `duration` has passed.
function useClock(running: boolean, duration: number) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!running) return;
    let frame = 0;
    const began = performance.now();
    const step = (now: number) => {
      setElapsed(now - began);
      if (now - began < duration) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [running, duration]);
  return elapsed;
}

// Brings an element to the middle of the screen once `active` turns true.
function useCentered<T extends HTMLElement>(active: boolean) {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (!active) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    ref.current?.scrollIntoView({ block: "center", behavior: reduced ? "auto" : "smooth" });
  }, [active]);
  return ref;
}

function Bubble({ player, text, shown, visible, follow, game }: { player: ThreadPlayer; text: string; shown: number; visible: boolean; follow: boolean; game: string }) {
  const message = text || "No message.";
  const typing = visible && shown < message.length;
  const ref = useCentered<HTMLLIElement>(follow && visible);
  return <li ref={ref} className={`flex items-end gap-2.5 ${player.you ? "" : "flex-row-reverse"} ${visible ? "motion-safe:animate-rise" : "invisible"}`}>
    <Avatar player={player} />
    <div className={`min-w-0 max-w-[85%] sm:max-w-[75%] ${player.you ? "" : "text-right"}`}>
      <p className="mb-1 wrap-anywhere text-xs font-semibold text-ink-muted">{player.name} <span className={SIDE_TEXT[player.side]}>{sideBadge(player.side, game)}</span></p>
      <p className={`whitespace-pre-wrap wrap-anywhere rounded-panel border px-4 py-2.5 text-left text-base leading-relaxed sm:text-lg ${player.side === "pro" ? "border-side-pro/40 bg-side-pro/10" : "border-side-con/40 bg-side-con/10"} ${player.you ? "rounded-bl-sm" : "rounded-br-sm"}`}>
        {/* While typing, screen readers get the whole message at once; after, there's one plain copy. */}
        {typing ? <><span className="sr-only">{message}</span>
          <span aria-hidden="true">{message.slice(0, Math.max(0, shown))}<span className="ml-0.5 inline-block h-4 w-0.5 translate-y-0.5 bg-current motion-safe:animate-pulse" /></span></>
          : visible ? message : null}
      </p>
    </div>
  </li>;
}

const CON_DELAY_MS = 600; // a beat between Pro finishing and Con starting

// Shown once a round has typed out, while the next round or the judge is on its way.
function Waiting() {
  return <li aria-hidden="true" className="flex justify-center gap-1.5 py-2 motion-safe:animate-fade">
    {[0, 1, 2].map(dot => <span key={dot} className="size-2 rounded-full bg-ink-faint motion-safe:animate-pulse" style={{ animationDelay: `${dot * 200}ms` }} />)}
  </li>;
}

function RevealedRound({ players, turns, animate, waiting, game }: { players: Record<Side, ThreadPlayer>; turns: Record<Side, string>; animate: boolean; waiting: boolean; game: string }) {
  // Pro speaks first; Con's bubble starts a beat after Pro's has finished typing.
  const proMs = (turns.pro || "No message.").length / TYPE_CHARS_PER_MS;
  const conStart = proMs + CON_DELAY_MS;
  const total = conStart + (turns.con || "No message.").length / TYPE_CHARS_PER_MS;
  const elapsed = useClock(animate, total);
  const at = animate ? elapsed : Infinity;
  return <ul className="space-y-4">
    <Bubble player={players.pro} text={turns.pro} visible shown={Math.ceil(at * TYPE_CHARS_PER_MS)} follow={animate} game={game} />
    <Bubble player={players.con} text={turns.con} visible={at >= conStart} shown={Math.ceil((at - conStart) * TYPE_CHARS_PER_MS)} follow={animate} game={game} />
    {waiting && at >= total && <Waiting />}
  </ul>;
}

function WritingRound({ players, progress, follow, game }: { players: Record<Side, ThreadPlayer>; progress: Record<Side, Progress>; follow: boolean; game: string }) {
  const ref = useCentered<HTMLUListElement>(follow);
  const first = players.pro.you ? "pro" : "con";
  const second = first === "pro" ? "con" : "pro";
  return <ul ref={ref} className="grid gap-5 sm:grid-cols-2">
    <Writing player={players[first]} progress={progress[first]} game={game} />
    <Writing player={players[second]} progress={progress[second]} game={game} />
  </ul>;
}

// `waiting` shows "…" after the newest round has typed out.
export default function DebateThread({ players, rounds, animate = false, waiting = false, headingLevel = "h2", game = DEFAULT_GAME }: {
  players: Record<Side, ThreadPlayer>; rounds: ThreadRound[]; animate?: boolean; waiting?: boolean; headingLevel?: "h2" | "h3"; game?: string;
}) {
  const reduced = useReducedMotion();
  const Heading = headingLevel;
  // Only the newest round types itself out; earlier ones are already read.
  const last = rounds.at(-1)?.round;
  return <div className="space-y-7">
    {rounds.map(({ round, turns, progress }) => <section key={round} aria-labelledby={`round-${round}`}>
      <Heading id={`round-${round}`} className="mb-3 text-center text-sm font-semibold text-ink-muted">{getRoundTitle(round, game)}</Heading>
      {turns ? <RevealedRound players={players} turns={turns} animate={animate && !reduced && round === last} waiting={waiting && round === last} game={game} />
        : progress && <WritingRound players={players} progress={progress} follow={animate && round !== "opening"} game={game} />}
    </section>)}
  </div>;
}
