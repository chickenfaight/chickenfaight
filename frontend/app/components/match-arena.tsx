"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type CSSProperties, type FormEvent, type Ref } from "react";
import { eloChangeColor, otherSide, SIDE_LABEL, SIDE_TEXT, signed } from "../lib/matches";
import { nextTier, TIER_FLOOR, TIER_LABEL, TIER_TEXT, tierRank } from "../lib/leagues";
import { displayName, formatSideLabel, getGameMeta, ROUNDS, TIERS, type ArenaModel, type ArenaPlayer, type ArenaRatingChange, type ArenaResult, type ArenaTopic, type Side } from "../lib/protocol";
import Button, { buttonClass } from "./button";
import CountUp from "./count-up";
import DebateThread, { getRoundTitle, type ThreadPlayer, type ThreadRound } from "./debate-thread";
import FaceOff, { type FaceOffPlayer } from "./face-off";
import JudgeScorecard from "./judge-scorecard";
import LobbyChat from "./lobby-chat";
import LeagueBadge from "./league-badge";
import LeagueTakeover, { type LeagueMoment } from "./league-takeover";
import Modal from "./modal";
import PageTransition from "./page-transition";
import { useMatch } from "./providers/match-provider";
import { useSession } from "./providers/session-provider";
import { useSocial } from "./providers/social-provider";
import Skeleton from "./skeleton";
import { Wordmark } from "./site-header";

// Ratings follow the verdict with a short animation.
const at = (ms: number): CSSProperties => ({ animationDelay: `${ms}ms` });

const PROMPT_COPY: Record<string, { label: string; placeholder: string }> = {
  Debate: { label: "Give your AI a strategy", placeholder: "How should your AI make its case?" },
  Poem: { label: "Guide your AI’s poem", placeholder: "What style, imagery, or angle should your AI use?" },
  "Historical Event Description": { label: "Guide your AI’s description", placeholder: "What details, perspective, or voice should your AI emphasize?" },
  "Short Story": { label: "Guide your AI’s story", placeholder: "What characters, plot, or tone should your AI use?" },
  "Movie Summary": { label: "Guide your AI’s summary", placeholder: "What style, humor, or focus should your AI use?" },
};

const PHASE_LABEL = {
  connecting: "Waiting for both players…",
  choosing: "Side selection is open",
  introducing: "Preparing the match…",
  prompting: "Write your prompt",
  writing: "The models are writing…",
  revealed: "Opening statements",
  judging: "The judge is deciding…",
  completed: "Debate complete",
  submitted: "Challenge posted",
};

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
}

function Countdown({ deadline, action, opponentReady = false }: { deadline: string | null; action: "choose" | "submit"; opponentReady?: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  const seconds = deadline ? Math.max(0, Math.ceil((Date.parse(deadline) - now) / 1000)) : null;
  if (seconds === null) return null;
  const urgent = seconds <= (action === "submit" ? 15 : 5);
  return <div className="shrink-0 text-right">
    <p className="text-xs font-semibold text-ink-muted">Time to {action}</p>
    <p className={`stat mt-1 text-3xl transition-colors duration-(--duration-slow) sm:text-4xl ${urgent ? "text-accent-ink" : opponentReady ? "text-gold" : ""}`} role="timer" aria-label={`Time remaining to ${action}`}>
      {`${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`}
    </p>
  </div>;
}

function SideChooser({ topic, deadline, disabled, chooseSide, headingRef, spectating }: {
  topic: ArenaTopic; deadline: string | null; disabled: boolean; chooseSide: (side: Side) => void; headingRef: Ref<HTMLHeadingElement>; spectating: boolean;
}) {
  if (spectating) return <>
    <h1 ref={headingRef} tabIndex={-1} aria-describedby="selection-topic" className="headline scroll-mt-28 rounded-control text-center text-5xl focus-ring sm:text-6xl">The players are picking sides</h1>
    <h2 id="selection-topic" className="max-w-2xl wrap-anywhere text-center text-xl font-semibold text-balance sm:text-2xl">{topic.topic}</h2>
    <div className="w-full max-w-4xl">
      <div className="mb-3 flex justify-end"><Countdown deadline={deadline} action="choose" /></div>
      <div className="grid gap-3 sm:grid-cols-2 sm:gap-5">
        {(["pro", "con"] as const).map(side => <div key={side} className="panel flex flex-col gap-2.5 p-panel">
          <span className={`headline text-3xl ${SIDE_TEXT[side]}`}>{SIDE_LABEL[side]}</span>
          <span className="whitespace-pre-wrap wrap-anywhere text-base leading-relaxed text-ink">{topic[`${side}_position`]}</span>
        </div>)}
      </div>
    </div>
  </>;
  return <>
    <h1 ref={headingRef} tabIndex={-1} aria-describedby="selection-topic" className="headline scroll-mt-28 rounded-control text-center text-5xl text-accent-ink focus-ring sm:text-6xl">Choose your side</h1>
    <h2 id="selection-topic" className="max-w-2xl wrap-anywhere text-center text-xl font-semibold text-balance sm:text-2xl">{topic.topic}</h2>
    <div className="w-full max-w-4xl">
      <div className="mb-3 flex justify-end"><Countdown deadline={deadline} action="choose" /></div>
      <div className="grid gap-3 sm:grid-cols-2 sm:gap-5">
        {(["pro", "con"] as const).map(side => <Button key={side} size="lg"
          className="h-auto! min-h-28 w-full min-w-0 cursor-pointer flex-col items-start! justify-start! gap-2.5 rounded-panel! px-4! py-4 text-left whitespace-normal! touch-manipulation scroll-mt-28 sm:min-h-44 sm:px-6! sm:py-6"
          aria-disabled={disabled} onClick={() => { if (!disabled) chooseSide(side); }}>
          <span className={`headline text-3xl ${SIDE_TEXT[side]}`}>{SIDE_LABEL[side]}</span>
          <span className="whitespace-pre-wrap wrap-anywhere text-base font-medium leading-relaxed text-ink sm:text-lg">{topic[`${side}_position`]}</span>
        </Button>)}
      </div>
    </div>
  </>;
}

function EloLine({ result, side, custom }: { result: ArenaResult; side: Side | null; custom: boolean }) {
  if (custom) return <p className="mt-5 text-sm text-ink-muted">Custom debates don’t change Elo.</p>;
  const mine = result.participants.find((participant) => participant.side === side);
  if (mine?.elo_before != null && mine.elo_after != null) {
    const change = mine.elo_after - mine.elo_before;
    return <p className="mt-5 flex items-baseline justify-center gap-3 animate-rise" style={at(220)}>
      <CountUp from={0} to={change} delay={220} format={signed} className={`stat text-5xl ${eloChangeColor(change)}`} />
      <span className="text-sm text-ink-muted">Elo · now <CountUp from={mine.elo_before} to={mine.elo_after} delay={220} className="stat text-2xl text-ink" /></span>
    </p>;
  }
  const note = result.status === "voided" ? "Voided debates don’t change ratings."
    : result.end_reason === "resigned" ? "Check debate history for any Elo change."
    : result.status === "forfeited" ? "Your Elo stays the same for this result."
    : "Your new rating will show in your debate history.";
  return <p className="mt-5 text-sm text-ink-muted">{note}</p>;
}

// The league moment a result earns the player: a promotion, a first placement, or a demotion.
function leagueMoment(change: ArenaRatingChange | undefined): LeagueMoment | null {
  if (!change?.league_after) return null;
  const { league_before: from, league_after: to } = change;
  if (from === null) return { kind: "placement", to, unlocks: change.unlocks };
  if (tierRank(to) > tierRank(from)) return { kind: "promotion", to, unlocks: change.unlocks };
  if (tierRank(to) < tierRank(from)) return { kind: "demotion", from, to };
  return null;
}

// Where the result leaves the player's league: placement progress, a new league, or a demotion warning.
function LeagueLine({ change }: { change: ArenaRatingChange | undefined }) {
  if (!change || change.elo_after === null) return null;
  const { league_before: from, league_after: to } = change;
  if (to === null) {
    // An older server sends no league fields at all.
    if (change.placement_left === null) return null;
    const left = change.placement_left;
    return <p className="mt-3 text-sm text-ink-muted animate-rise" style={at(300)}>
      {left > 0 ? `Placement: ${left} more ${left === 1 ? "debate" : "debates"} to reveal your league.` : "Your league will show on your profile."}
    </p>;
  }
  const lower = TIERS[tierRank(to) - 1];
  return <p className="mt-3 flex flex-wrap items-center justify-center gap-2 text-sm text-ink-muted animate-rise" style={at(300)}>
    <LeagueBadge tier={to} size={22} label={false} />
    <span>
      {from !== to ? <><span className={`font-semibold ${TIER_TEXT[to]}`}>{TIER_LABEL[to]} league</span>{from && (tierRank(to) > tierRank(from) ? " · promoted" : " · demoted")}</>
        : <><span className={`font-semibold ${TIER_TEXT[to]}`}>{TIER_LABEL[to]} league</span>{change.league_at_risk && lower
          ? <span className="text-loss"> · Demotion risk: finish your next debate at {TIER_FLOOR[to]}+ Elo to stay</span>
          : nextTier(to) ? ` · ${Math.max(0, TIER_FLOOR[nextTier(to)!] - change.elo_after)} Elo to ${TIER_LABEL[nextTier(to)!]}` : ""}</>}
    </span>
  </p>;
}

const MODEL_KIND = { cloud: "Cloud", device: "Device", endpoint: "Endpoint" } satisfies Record<ArenaModel["kind"], string>;

// Which model plays each side. One cloud model shared by both sides shows once; a player's own
// device or endpoint shows its name and model ID, and a custom lobby host's judge shows too.
function ModelLine({ fallback, participants, judge, game }: { fallback: string | null; participants: ArenaPlayer[]; judge: { name: string; model: string } | null; game: string }) {
  const models = (["pro", "con"] as const).flatMap(side => {
    const model = participants.find(participant => participant.side === side)?.model;
    return model ? [{ side, model }] : [];
  });
  const shared = models.length === 2 && models.every(({ model }) => model.kind === "cloud" && model.name === models[0].model.name);
  const label = (side: Side) => game === "Debate" ? SIDE_LABEL[side] : formatSideLabel(side, game);
  return <div className="mb-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-sm text-ink-muted sm:justify-center">
    <p className="wrap-anywhere">Game · <span className="font-semibold text-ink">{getGameMeta(game).name}</span></p>
    {models.length < 2 || shared ? <p className="wrap-anywhere">Model · <span className="font-semibold text-ink">{models[0]?.model.name ?? fallback}</span></p>
      : models.map(({ side, model }) => <p key={side} className="wrap-anywhere">
        <span className={`font-semibold ${SIDE_TEXT[side]}`}>{label(side)}</span> · <span className="font-semibold text-ink">{model.name}</span>
        {model.kind !== "cloud" && <> <span className="text-ink-faint">({model.model}, {MODEL_KIND[model.kind].toLowerCase()})</span></>}
      </p>)}
    {judge && <p className="wrap-anywhere">Judge · <span className="font-semibold text-ink">{judge.name}</span> <span className="text-ink-faint">({judge.model})</span></p>}
  </div>;
}

export default function MatchArena() {
  const { state, chooseSide, submitPrompt, resign } = useMatch();
  const { user } = useSession();
  const { lobby } = useSocial();
  const { spectating, custom } = state;
  const router = useRouter();
  const [confirmLeave, setConfirmLeave] = useState(false);
  const [leaveState, setLeaveState] = useState<"idle" | "leaving" | "unconfirmed">("idle");
  const leaving = leaveState === "leaving";
  const [draft, setDraft] = useState("");
  // The league takeover shows once per result, a moment after the verdict appears.
  const [moment, setMoment] = useState<LeagueMoment | null>(null);
  const chooserTitle = useRef<HTMLHeadingElement>(null);
  const introTitle = useRef<HTMLHeadingElement>(null);
  const assignedSideTitle = useRef<HTMLHeadingElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const argumentTitle = useRef<HTMLHeadingElement>(null);
  const verdictTitle = useRef<HTMLHeadingElement>(null);
  const { phase, disconnected, error, promptClosed, topic, result } = state;
  const previousPhase = useRef(phase);
  const choosing = phase === "choosing";
  const introducing = phase === "introducing";
  const composing = phase === "prompting";
  const judging = phase === "judging";
  const completed = phase === "completed";
  const submitted = phase === "submitted";
  const hosting = state.asyncRole === "host";
  // A spectator sees Pro on the left, where a player sees themself.
  const playerSide = state.side ?? (spectating && state.participants.length ? "pro" : null);
  const opponentSide = playerSide === null ? null : otherSide(playerSide);
  // A no-show or resignation can decide the result before the arena has assigned the sides.
  const ownSide = spectating ? null : playerSide ?? result?.participants.find(participant => participant.user_id === user?.id)?.side ?? null;
  const canEdit = !disconnected && !promptClosed;
  const opponentReady = opponentSide !== null && state.ready.includes(opponentSide);
  const promptUrgency = composing && !spectating && canEdit && opponentReady;
  // Before the models start, a player who has submitted is waiting on the other prompt.
  const waitingForOpponent = !spectating && phase === "writing" && state.round === "opening" && !opponentReady
    && !state.progress.opening.pro.chars && !state.progress.opening.con.chars;
  // A daily challenge may cap the prompt below the usual 2,000 characters; the server checks every twist.
  const promptLimit = Math.min(2000, state.challenge?.max_chars ?? 2000);

  useEffect(() => {
    const previous = previousPhase.current;
    previousPhase.current = phase;
    if (phase === "prompting" && error && !disconnected && !confirmLeave) {
      textarea.current?.focus();
      return;
    }
    if (previous === phase || leaving) return;
    if (phase === "completed" || phase === "submitted") {
      // Focus after a pending leave dialog has closed.
      const frame = requestAnimationFrame(() => verdictTitle.current?.focus());
      return () => cancelAnimationFrame(frame);
    }
    if (confirmLeave || disconnected) return;
    if (phase === "choosing") chooserTitle.current?.focus();
    if (phase === "introducing") introTitle.current?.focus();
    if (phase === "prompting" && (previous === "choosing" || previous === "introducing")) assignedSideTitle.current?.focus();
    if (previous === "prompting" || (previous === "revealed" && phase === "writing")) argumentTitle.current?.focus();
  }, [phase, error, disconnected, leaving, confirmLeave]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canEdit) submitPrompt(draft);
  }

  const game = getGameMeta(state.game);
  const promptCopy = PROMPT_COPY[game.name] ?? { label: "Give your AI a strategy", placeholder: "How should your AI respond?" };
  const sideLabel = (side: Side) => game.name === "Debate" ? SIDE_LABEL[side] : formatSideLabel(side, state.game);

  // The face-off: the server's players when it sent them, else this session and an unnamed opponent.
  function player(you: boolean): FaceOffPlayer {
    const side = you ? playerSide : opponentSide;
    const entry = state.participants.find(participant => participant.side === side);
    const known = entry?.user ?? (you && !spectating && user?.tag ? { id: user.id, tag: user.tag, username: user.username, avatar_url: user.avatar_url } : null);
    const rating = state.result?.participants.find((participant) => participant.side === side);
    return {
      side, you: you && !spectating, name: known ? displayName(known) : spectating && side ? sideLabel(side) : you ? "You" : hosting ? "Whoever answers" : "Opponent", tag: known?.tag ?? null, avatarUrl: known?.avatar_url ?? null,
      elo: rating?.elo_before ?? entry?.elo ?? null, eloAfter: rating?.elo_after ?? null, winner: side !== null && state.result?.winner === side,
      league: rating?.elo_after != null ? rating.league_after : entry?.league ?? null, title: entry?.title ?? null, frame: entry?.frame ?? null,
    };
  }
  const me = player(true);
  const them = player(false);
  // Each side in the thread: name, chicken (null draws a robot for a cloud model), and a seed for its color.
  const threadPlayers = Object.fromEntries((["pro", "con"] as const).map(side => {
    const entry = state.participants.find(participant => participant.side === side);
    const shown = side === playerSide ? me : side === opponentSide ? them : null;
    return [side, { side, you: !spectating && side === (playerSide ?? ownSide), name: shown?.name ?? sideLabel(side),
      chicken: entry ? entry.chicken : null, seed: `${entry?.user_id ?? ""}:${side}` } satisfies ThreadPlayer];
  })) as Record<Side, ThreadPlayer>;
  const liveRounds: ThreadRound[] = ROUNDS.filter(round => round === "opening" || state.round === "rebuttal")
    .map(round => ({ round, turns: state.revealed[round], progress: state.progress[round] }));
  const resultRounds: ThreadRound[] = result ? ROUNDS.flatMap(round => {
    const turns = result.turns.filter(turn => turn.phase === round);
    if (!turns.length) return [];
    const text = (side: Side) => turns.find(turn => turn.side === side)?.content ?? "";
    return [{ round, turns: { pro: text("pro"), con: text("con") } }];
  }) : [];

  const ownChange = result?.participants.find(participant => participant.side === ownSide);
  // A string key, so the timer starts once per result rather than on every render.
  const earned = JSON.stringify(leagueMoment(ownChange));
  useEffect(() => {
    const value = JSON.parse(earned) as LeagueMoment | null;
    if (!value) return;
    const timer = setTimeout(() => setMoment(value), 1100);
    return () => clearTimeout(timer);
  }, [earned]);

  const won = result?.winner != null && (ownSide ? result.winner === ownSide : result.end_reason === "no_show");
  const VerdictHeading = topic ? "h2" : "h1";
  const ReasonHeading = topic ? "h3" : "h2";
  const live = !completed && !submitted && !disconnected;
  const openingTitle = getRoundTitle("opening", state.game);
  const rebuttalTitle = state.game === "Debate" ? "Response time" : getRoundTitle("rebuttal", state.game);
  const readyNote = (["pro", "con"] as const).filter(side => state.ready.includes(side)).map(side => `${sideLabel(side)} has submitted.`).join(" ");
  const stage = spectating && composing ? { title: "Writing prompts", note: readyNote || "Each player has two minutes to give their model a strategy. You won’t see the prompts." }
    : waitingForOpponent ? { title: "Prompt submitted", note: "Waiting for your opponent’s prompt. The models start once both are in." }
    : phase === "revealed" ? { title: state.round === "rebuttal" ? rebuttalTitle : openingTitle, note: "" }
    : phase === "judging" ? { title: "The judge is deciding", note: "The judge reads all four messages. Your prompts stay private." }
    : state.round === "rebuttal" ? { title: rebuttalTitle, note: "Each model is answering the other’s opening. Both appear together when they’re done." }
    : { title: openingTitle, note: "Both models are writing. Nothing shows until both are done." };
  const leaveTitle = judging ? "Leave before the verdict?" : disconnected ? "Connection lost" : hosting ? "Leave without posting?" : "Leave and forfeit?";
  const leaveDescription = judging ? "The judge will finish the debate. Your verdict and any rewards will appear in debate history."
    : disconnected ? "Return to the lobby and check debate history for the outcome."
    : hosting ? "Your challenge won’t be posted. Nothing is recorded and your rating doesn’t change."
    : custom ? "This counts as a loss and your opponent wins. Custom debates don’t change Elo."
    : "This counts as a loss. You’ll lose Elo and your opponent will win.";
  const home = custom ? "/lobby" : "/";
  async function leave() {
    if (leaving) return;
    setLeaveState("leaving");
    if (judging || disconnected) {
      router.push(home);
      return;
    }
    const outcome = await resign();
    if (outcome === "result" || outcome === "judging") router.push(home);
    if (outcome === "unconfirmed") setLeaveState("unconfirmed");
  }

  const status = disconnected ? topic ? "Connection lost" : "Debate unavailable"
    : composing && promptClosed ? "Prompt window closed"
    : promptUrgency ? "Your opponent has submitted their prompt."
    : (phase === "writing" || phase === "revealed") && state.round === "rebuttal" ? "Response time"
    : choosing && state.pickPending ? "Locking in your side…"
    : spectating && (choosing || composing) ? (choosing ? "The players are picking sides" : "The players are writing prompts")
    : phase === "completed" ? `${game.name} complete`
    : PHASE_LABEL[phase];

  const chat = custom && lobby;
  return <PageTransition><div className={`min-h-svh bg-canvas font-sans text-ink ${chat ? "lg:pr-84" : ""}`}>
    <a href="#main-content" className="fixed left-4 top-4 z-50 -translate-y-24 rounded-control bg-ink px-5 py-3 text-sm font-semibold text-canvas focus:translate-y-0 focus-ring">Skip to content</a>
    <header className="sticky top-0 z-30 border-b border-line bg-canvas">
      <div className="mx-auto grid min-h-14 max-w-6xl grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-gutter py-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        <div className="justify-self-start"><Wordmark /></div>
        <p role="status" className={`order-3 col-span-2 text-sm font-semibold sm:order-none sm:col-span-1 ${disconnected ? "text-danger" : promptUrgency ? "text-gold" : "text-ink-muted"}`}>{status}</p>
        <div className="justify-self-end">
          {live && !spectating ? <Button variant="ghost" aria-haspopup="dialog" aria-disabled={!state.connected}
            onClick={() => { if (state.connected) setConfirmLeave(true); }}>Leave debate…</Button>
            : <Link href={spectating || custom ? "/lobby" : "/"} className={buttonClass("ghost", "md")}>Back to lobby</Link>}
        </div>
      </div>
    </header>
    <LeagueTakeover moment={moment} player={{ name: me.name, avatarUrl: me.avatarUrl }} onClose={() => setMoment(null)} />
    <Modal open={!completed && confirmLeave} busy={leaving} onClose={() => setConfirmLeave(false)} title={leaveTitle} width="sm"
      description={<span aria-live="polite">{leaveDescription}</span>}>
      {leaveState === "unconfirmed" && !judging && <p role="alert" className="mt-3 text-sm text-danger">
        {disconnected ? "We couldn’t confirm your forfeit." : "We couldn’t confirm your forfeit. Try again or stay to see the result."}
      </p>}
      <form method="dialog" onSubmit={event => { if (leaving) event.preventDefault(); }} className="mt-6 flex flex-wrap justify-end gap-2 sm:gap-3">
        <Button type="submit" autoFocus aria-disabled={leaving}>Stay</Button>
        <Button variant={judging || disconnected || hosting ? "primary" : "danger"} aria-disabled={leaving} onClick={() => void leave()}>
          {leaving ? "Leaving…" : disconnected ? "Back to lobby" : judging ? "Leave debate" : hosting ? "Leave" : "Forfeit and leave"}
        </Button>
      </form>
    </Modal>

    {submitted ? <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-[720px] scroll-mt-28 px-gutter pb-12 pt-8 text-center sm:pt-12">
      <h1 ref={verdictTitle} tabIndex={-1} className="headline mx-auto w-fit scroll-mt-28 rounded-control text-5xl text-accent-ink focus-ring sm:text-6xl">Challenge posted</h1>
      {topic && <p className="mx-auto mt-4 max-w-2xl wrap-anywhere text-lg font-semibold text-balance">{topic.topic}</p>}
      {playerSide && <p className={`mt-2 text-sm font-semibold ${SIDE_TEXT[playerSide]}`}>Your side · {SIDE_LABEL[playerSide]}</p>}
      <p className="mx-auto mt-5 max-w-[60ch] text-base leading-relaxed text-ink-muted">
        The debate plays when another player answers your challenge, and the verdict arrives in your notifications.
        {state.expiresAt && <> If nobody answers by {formatTime(state.expiresAt)}, it expires and doesn’t count.</>}
        {" "}You can withdraw it from Play until someone answers.
      </p>
      {state.prompt !== null && <details className="mx-auto mt-6 max-w-2xl rounded-control border border-line bg-surface px-4 py-3 text-left">
        <summary className="cursor-pointer rounded-sm text-sm font-semibold focus-ring">Your prompt</summary>
        <p className="mt-2 whitespace-pre-wrap wrap-anywhere text-base leading-relaxed">{state.prompt}</p>
      </details>}
      <div className="mt-8 flex flex-wrap justify-center gap-3">
        <Link href="/" className={buttonClass("primary", "lg", "px-9")}>Find a live debate</Link>
        <Link href="/notifications" className={buttonClass("secondary", "lg")}>Notifications</Link>
      </div>
    </main> : topic && (choosing || introducing) ? <main id="main-content" tabIndex={-1}
      className="mx-auto flex min-h-[calc(100svh-6rem)] w-full flex-col items-center justify-center gap-4 scroll-mt-28 px-gutter py-5 sm:gap-6 sm:py-8">
      {choosing ? <SideChooser topic={topic} deadline={state.deadline} disabled={disconnected || state.pickPending} chooseSide={chooseSide} headingRef={chooserTitle} spectating={spectating} /> : <>
        <div className="w-full max-w-2xl text-center motion-safe:animate-fade">
          <h1 ref={introTitle} tabIndex={-1} aria-describedby={playerSide && game.has_positions ? "intro-position" : undefined} className="headline mx-auto w-fit max-w-full scroll-mt-28 rounded-control text-5xl focus-ring sm:text-6xl">
            {spectating ? <><span className={SIDE_TEXT.pro}>{sideLabel("pro")}</span> vs <span className={SIDE_TEXT.con}>{sideLabel("con")}</span></>
              : <>Your side{playerSide && <> · <span className={SIDE_TEXT[playerSide]}>{sideLabel(playerSide)}</span></>}</>}
          </h1>
          {playerSide && !spectating && game.has_positions && <p id="intro-position" className="mt-2 whitespace-pre-wrap wrap-anywhere text-base leading-relaxed text-ink-muted sm:text-xl">{topic[`${playerSide}_position`]}</p>}
        </div>
        <div className="panel w-full max-w-4xl px-3 py-5 sm:px-7 sm:py-8"><FaceOff you={me} opponent={them} presentation="intro" game={state.game} /></div>
        <p className="max-w-2xl wrap-anywhere text-center text-lg font-semibold text-balance text-ink-muted sm:text-xl">{topic.topic}</p>
      </>}
      {error && <p role="alert" className="max-w-xl text-center text-sm text-danger">{error}</p>}
    </main> : !topic && !result ? <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-[880px] scroll-mt-28 px-gutter pb-12 pt-4 sm:pt-7">
      {error ? <p role="alert" className="text-sm text-danger">{error}</p>
        : <div aria-hidden="true"><Skeleton label="Waiting for both players…" variant="block" height="h-16" /></div>}
    </main> : <main id="main-content" tabIndex={-1} className={`mx-auto w-full min-w-0 scroll-mt-28 px-gutter pb-12 pt-4 sm:pt-7 ${completed ? "max-w-[980px]" : "max-w-[880px]"}`}>
      {!completed && <div className="mb-5 rounded-control border border-line bg-surface px-3 py-2 sm:mb-6 sm:px-5 sm:py-3">
        <FaceOff you={me} opponent={them} presentation="compact" game={state.game} />
      </div>}

      {topic && <section aria-labelledby="topic-title" className="sm:text-center">
        <ModelLine fallback={state.model_display_name} participants={state.participants} judge={state.judge} game={state.game} />
        {state.asyncRole === "guest" && !completed && <p className="mb-2 text-sm text-ink-muted">You’re answering a posted challenge: your opponent wrote their prompt earlier.</p>}
        <h1 id="topic-title" className={`wrap-anywhere font-bold tracking-tight sm:mx-auto sm:text-balance ${composing ? "max-w-[700px] text-3xl sm:text-4xl" : "text-2xl sm:text-3xl"}`}>{topic.topic}</h1>
        {composing && playerSide && !spectating ? <div className="mt-4 flex items-start justify-between gap-4 border-y border-line py-3 text-left sm:mt-5 sm:items-center">
          <div className="min-w-0">
            <h2 ref={assignedSideTitle} tabIndex={-1} aria-describedby={game.has_positions ? "prompt-position" : undefined} className={`w-fit scroll-mt-28 rounded-control text-sm font-semibold focus-ring ${SIDE_TEXT[playerSide]}`}>Your side · {sideLabel(playerSide)}</h2>
            {game.has_positions && <p id="prompt-position" className="mt-1 wrap-anywhere text-base text-ink-muted">{topic[`${playerSide}_position`]}</p>}
          </div>
          {canEdit && <Countdown key={state.deadline} deadline={state.deadline} action="submit" opponentReady={opponentReady} />}
        </div> : null}
        {composing && playerSide && !spectating ? null : playerSide && opponentSide && !spectating && <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm font-semibold sm:justify-center">
          <span className={SIDE_TEXT[playerSide]}>{completed ? "You" : "Your side"} · {sideLabel(playerSide)}</span>
          {completed && <span className={SIDE_TEXT[opponentSide]}>Opponent · {sideLabel(opponentSide)}</span>}
        </p>}
      </section>}

      {!composing && error && <p role="alert" className="mt-4 text-sm text-danger">{error}</p>}

      {composing && !spectating ? <form method="post" onSubmit={submit} className="mt-4 sm:mt-5">
        <label htmlFor="player-prompt" className="block text-lg font-semibold sm:text-xl">{promptCopy.label}</label>
        {state.challenge && <p id="prompt-challenge" className="mt-2 rounded-control border border-gold/30 bg-gold/[0.06] px-3 py-2 text-sm text-ink"><span className="font-bold text-gold">{state.challenge.title}.</span> {state.challenge.description}</p>}
        {error && <p id="prompt-error" role="alert" className="mt-2 text-sm text-danger">{error}</p>}
        <textarea ref={textarea} id="player-prompt" value={draft} onChange={event => setDraft(event.target.value)} maxLength={promptLimit} readOnly={!canEdit}
          placeholder={promptCopy.placeholder} className="mt-2.5 block h-28 w-full scroll-mt-28 scroll-mb-20 resize-y rounded-control border border-line-strong bg-inset px-3.5 py-3 text-base leading-relaxed text-ink placeholder:text-ink-faint transition-colors duration-(--duration-fast) hover:border-ink-faint focus-ring sm:h-48 sm:px-5 sm:py-4"
          aria-invalid={Boolean(error && canEdit)} aria-describedby={`${game.has_positions ? "prompt-position " : ""}${state.challenge ? "prompt-challenge " : ""}${error ? "prompt-error " : ""}prompt-count prompt-privacy`} />
        <div className="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-2 bg-canvas py-2 sm:static">
          <p id="prompt-count" className="text-sm tabular-nums text-ink-muted">{draft.length} / {promptLimit} characters</p>
          <Button type="submit" variant="primary" size="lg" aria-disabled={!draft.trim() || !canEdit}>Submit prompt</Button>
        </div>
        <p id="prompt-privacy" className="mt-1.5 max-w-[72ch] text-sm text-ink-muted">{hosting
          ? "Your challenge waits up to 12 hours for an opponent. Your prompt is stored encrypted until the debate ends or the challenge expires, and is never shown to anyone. The judge and your opponent see generated arguments, which may repeat parts of your prompt."
          : "Your prompt goes to the model playing your side, whether it’s a provided model or your own. The judge and your opponent see generated responses, which may repeat parts of your prompt."}</p>
      </form> : completed && result ? <>
        <section aria-labelledby="verdict-title" className="panel mt-6 p-panel text-center sm:py-8">
          <VerdictHeading ref={verdictTitle} tabIndex={-1} id="verdict-title" className={`headline scroll-mt-28 rounded-control text-6xl focus-ring ${result.winner === null ? "text-ink-muted" : won ? "text-gold" : "text-ink"}`}>
            {result.winner === null ? `${game.name} voided.` : spectating ? `${sideLabel(result.winner)} won.` : won ? "You won." : ownSide ? "You lost." : `${game.name} ended.`}
          </VerdictHeading>
          {result.scorecard && <JudgeScorecard scorecard={result.scorecard} you={ownSide} heading={ReasonHeading} game={state.game} />}
          <div className={result.scorecard ? "mt-6 border-t border-line pt-5" : "mt-4"}>
            <ReasonHeading className="text-lg font-semibold">{result.end_reason !== "judged" ? `Why the ${game.name === "Debate" ? "debate" : "match"} ended`
              : spectating && result.winner ? `Why the judge chose ${sideLabel(result.winner)}` : won ? "Why the judge chose you" : "Why the judge chose your opponent"}</ReasonHeading>
            <p className="mx-auto mt-1.5 max-w-[72ch] whitespace-pre-wrap wrap-anywhere text-base leading-relaxed text-ink-muted">{result.reason}</p>
          </div>
          {!spectating && <EloLine result={result} side={ownSide} custom={custom} />}
          <LeagueLine change={ownChange} />
          {playerSide && <div className="well mx-auto mt-5 max-w-3xl px-3 py-3 text-left sm:px-5 sm:py-4"><FaceOff you={me} opponent={them} label="Ratings after the match" game={state.game} /></div>}
        </section>
        {resultRounds.length > 0 && <section aria-labelledby="debate-title" className="panel mt-stack p-panel">
          <h2 id="debate-title" className="mb-5 text-lg font-semibold">The {game.name === "Debate" ? "debate" : "match"}</h2>
          <DebateThread players={threadPlayers} rounds={resultRounds} headingLevel="h3" game={state.game} />
          {state.prompt !== null && <details className="mt-6 border-t border-line pt-4">
            <summary className="cursor-pointer rounded-sm text-sm font-semibold focus-ring">Your prompt</summary>
            <p className="mt-2 whitespace-pre-wrap wrap-anywhere text-base leading-relaxed">{state.prompt}</p>
          </details>}
        </section>}
        <div className="mt-8 text-center">{custom
          ? <Link href="/lobby" className={buttonClass("primary", "lg", "px-9")}>Back to the lobby</Link>
          : <Link href="/" className={buttonClass("primary", "lg", "px-9")}>Find another match</Link>}</div>
      </> : (playerSide || spectating) && <div className="mt-6">
        {state.prompt !== null && <details className="mb-5 rounded-control border border-line bg-surface px-4 py-3">
          <summary className="cursor-pointer rounded-sm text-sm font-semibold focus-ring">Your prompt</summary>
          <p className="mt-2 whitespace-pre-wrap wrap-anywhere text-base leading-relaxed">{state.prompt}</p>
        </details>}
        <div className="mb-5 text-center">
          <h2 ref={argumentTitle} tabIndex={-1} className="headline mx-auto w-fit scroll-mt-28 rounded-control text-4xl focus-ring sm:text-5xl">{stage.title}</h2>
          {stage.note && <p className="mt-1.5 text-sm text-ink-muted">{stage.note}</p>}
        </div>
        <DebateThread players={threadPlayers} rounds={liveRounds} animate waiting={phase === "revealed"} headingLevel="h3" game={state.game} />
        {/* Room below the thread, so the newest message can scroll to the middle of the screen. */}
        <div aria-hidden="true" className="h-[40svh]" />
      </div>}
    </main>}
    {/* A custom match keeps its lobby's chat on the right, for players and spectators alike; phones put it below. */}
    {chat && <div className="mx-auto w-full max-w-[880px] px-gutter pb-12 lg:fixed lg:bottom-4 lg:right-4 lg:top-18 lg:z-20 lg:w-80 lg:max-w-none lg:p-0">
      <LobbyChat lobby={lobby} className="max-h-[28rem] lg:h-full lg:max-h-none" />
    </div>}
  </div></PageTransition>;
}
