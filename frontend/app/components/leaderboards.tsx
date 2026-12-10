"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import { TIER_FLOOR, TIER_LABEL, TIER_TEXT } from "../lib/leagues";
import { displayName, parseLadders, parseLeaderboard, TIERS, type Ladder, type LeaderboardEntry, type Tier } from "../lib/protocol";
import { profileHref } from "../lib/routes";
import Avatar from "./avatar";
import AvatarFrame from "./avatar-frame";
import Button, { buttonClass } from "./button";
import LeagueBadge from "./league-badge";
import EmptyState from "./empty-state";
import ErrorState from "./error-state";
import PageHeader from "./page-header";
import { useSession } from "./providers/session-provider";
import Skeleton from "./skeleton";

const PAGE_SIZE = 20;
const MAX_PLAYERS = 50;

type Standings = {
  entries: LeaderboardEntry[];
  nextOffset: number | null;
  status: "loading" | "ready" | "error";
};

function StandingsTable({ ladder }: { ladder: Ladder }) {
  const router = useRouter();
  const meId = useSession().user?.id ?? null;
  const [state, setState] = useState<Standings>({ entries: [], nextOffset: 0, status: "loading" });
  const pending = useRef<AbortController | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);

  const fetchPage = useCallback((offset: number) => {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    const limit = Math.min(PAGE_SIZE, MAX_PLAYERS - offset);
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    api(`/v1/ladders/${encodeURIComponent(ladder.slug)}/leaderboard?${params}`, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        const page = parseLeaderboard(data);
        setState((previous) => ({
          // A rating can change between requests and move a player onto the next page.
          entries: [...previous.entries, ...page.filter(({ user }) => !previous.entries.some((entry) => entry.user.id === user.id))],
          nextOffset: page.length === limit && offset + limit < MAX_PLAYERS ? offset + limit : null,
          status: "ready",
        }));
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) router.replace("/login");
        else setState((previous) => ({ ...previous, status: "error" }));
      })
      .finally(() => {
        if (pending.current === controller) pending.current = null;
      });
  }, [ladder.slug, router]);

  useEffect(() => {
    fetchPage(0);
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [fetchPage]);

  const { entries, nextOffset, status } = state;
  const loadMore = useCallback(() => {
    if (nextOffset === null || pending.current) return;
    setState((previous) => ({ ...previous, status: "loading" }));
    fetchPage(nextOffset);
  }, [fetchPage, nextOffset]);

  useEffect(() => {
    const target = sentinel.current;
    if (!target || status !== "ready" || nextOffset === null || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver((intersections) => {
      if (intersections.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        loadMore();
      }
    });
    observer.observe(target);
    return () => observer.disconnect();
  }, [loadMore, nextOffset, status]);

  const message = status === "loading" ? (entries.length ? "Loading more players…" : "")
    : status === "error" ? (entries.length ? "Couldn’t load more players." : "")
    : entries.length === 0 ? ""
    : nextOffset === null ? `Showing ${entries.length} ranked ${entries.length === 1 ? "player" : "players"}.` : "";

  if (entries.length === 0) {
    return status === "loading" ? <Skeleton label="Loading rankings…" variant="rows" count={6} />
      : status === "error" ? <ErrorState message="Couldn’t load rankings." onRetry={loadMore} />
      : <EmptyState title="No ranked players on this ladder yet." action={<Link href="/" className={buttonClass("primary")}>Find a debate</Link>}>Players appear here after their 3 placement debates on this ladder.</EmptyState>;
  }

  const podium = entries.slice(0, 3);
  const groups = tierGroups(entries.slice(3));
  return (
    <div>
      <Podium entries={podium} meId={meId} />
      {groups.map(({ tier, rows }) => <section key={`${tier}-${rows[0].rank}`} aria-labelledby={`tier-${tier}-${rows[0].rank}`} className="mt-stack">
        <h2 id={`tier-${tier}-${rows[0].rank}`} className="flex items-center gap-3 px-1">
          <LeagueBadge tier={tier} size={26} label={false} phase={rows[0].rank / 3} />
          <span className={`headline text-xl ${TIER_TEXT[tier]}`}>{TIER_LABEL[tier]}</span>
          <span className="text-xs text-ink-faint">{TIER_FLOOR[tier]}+ Elo</span>
          <span aria-hidden="true" className="h-px flex-1 bg-line" />
        </h2>
        <ol start={rows[0].rank} className="panel mt-2 overflow-hidden">
          {rows.map(entry => <StandingRow key={entry.user.id} entry={entry} me={entry.user.id === meId} />)}
        </ol>
      </section>)}
      <div ref={sentinel} className="mt-4 flex min-h-8 items-center gap-3">
        <p aria-live="polite" className={`text-sm ${status === "error" ? "text-danger" : "text-ink-faint"}`}>{message}</p>
        {status === "error" && <Button size="sm" onClick={loadMore}>Try again</Button>}
        {status === "ready" && nextOffset !== null && <Button size="sm" onClick={loadMore}>Load more</Button>}
      </div>
    </div>
  );
}

// Rows split at each league's Elo floor. A player one result from demotion keeps their badge, so they
// can sit under the league below.
function tierGroups(entries: LeaderboardEntry[]): { tier: Tier; rows: LeaderboardEntry[] }[] {
  const groups: { tier: Tier; rows: LeaderboardEntry[] }[] = [];
  for (const entry of entries) {
    const tier = [...TIERS].reverse().find(candidate => entry.rating.elo >= TIER_FLOOR[candidate]) ?? "bronze";
    const last = groups.at(-1);
    if (last?.tier === tier) last.rows.push(entry);
    else groups.push({ tier, rows: [entry] });
  }
  return groups;
}

// One player: the whole row opens their profile.
function StandingRow({ entry: { rank, user, rating }, me }: { entry: LeaderboardEntry; me: boolean }) {
  const league = rating.league;
  return <li className="border-t border-line first:border-t-0">
    <Link href={profileHref(user.tag)} prefetch={false}
      className={`group flex min-h-14 items-center gap-3 px-3 py-2 transition-colors duration-(--duration-fast) focus-ring sm:gap-4 sm:px-5 ${me ? "bg-accent-wash" : "hover:bg-white/[0.03]"}`}>
      <span className="stat w-9 shrink-0 text-xl text-ink-muted sm:w-12"><span className="sr-only">Rank </span>{rank}</span>
      <span className="hidden sm:block"><Avatar name={displayName(user)} url={user.avatar_url} size={32} /></span>
      <span className="flex min-w-0 flex-1 items-center gap-2">
        <span className="min-w-0">
          <span className="block truncate font-semibold group-hover:underline">{displayName(user)}</span>
          <span className="block truncate text-xs text-ink-faint">@{user.tag}{rating.league_at_risk && <span className="ml-2 text-loss">Demotion risk</span>}</span>
        </span>
        {league && <LeagueBadge tier={league} size={22} phase={rank / 3} />}
        {me && <span className="shrink-0 text-xs font-semibold text-accent-ink">You</span>}
      </span>
      <span className="shrink-0 text-right"><span className="stat text-2xl">{rating.elo}</span><span className="ml-1 hidden text-xs text-ink-faint sm:inline">{rating.wins}–{rating.losses}</span></span>
    </Link>
  </li>;
}

const MEDAL = [
  { text: "text-gold", ring: "border-gold/70", border: "border-gold/30", lift: "lg:-mt-6 lg:pb-10" },
  { text: "text-silver", ring: "border-silver/60", border: "border-silver/20", lift: "" },
  { text: "text-bronze", ring: "border-bronze/60", border: "border-bronze/25", lift: "" },
];

// The top three, first place raised in the middle. Read in rank order; laid out 2-1-3.
function Podium({ entries, meId }: { entries: LeaderboardEntry[]; meId: string | null }) {
  return (
    <ol aria-label="Top three" className="grid grid-cols-1 items-end gap-stack pt-6 lg:grid-cols-3">
      {entries.map(({ rank, user, rating }, index) => {
        const medal = MEDAL[index];
        const me = user.id === meId;
        return <li key={user.id} className={`min-w-0 animate-rise ${index === 0 ? "lg:order-2" : index === 1 ? "lg:order-1" : "lg:order-3"}`} style={{ animationDelay: `${[0, 90, 180][index]}ms` }}>
          <Link href={profileHref(user.tag)} prefetch={false}
            className={`panel group flex flex-col items-center px-5 pb-7 pt-7 text-center transition-[transform,border-color] duration-(--duration-base) hover:-translate-y-1 focus-ring ${medal.border} ${medal.lift} ${me ? "bg-accent-wash" : ""}`}>
            <span className={`stat text-6xl ${medal.text}`}><span className="sr-only">Rank </span>{rank}</span>
            <span className="mt-4"><AvatarFrame name={displayName(user)} url={user.avatar_url} size={index === 0 ? 76 : 64} frame="frame.plain" ring={`border-2 ${medal.ring}`} league={rating.league} /></span>
            <span className="mt-3 block max-w-full truncate text-base font-bold group-hover:underline">{displayName(user)}</span>
            <span className="block max-w-full truncate text-xs text-ink-faint">@{user.tag}{me && <span className="eyebrow ml-2 text-accent-ink">You</span>}</span>
            {rating.league && <span className={`eyebrow mt-2 ${TIER_TEXT[rating.league]}`}>{TIER_LABEL[rating.league]}{rating.league_at_risk && <span className="text-loss"> · Demotion risk</span>}</span>}
            <span className="mt-3 flex items-baseline gap-1.5"><span className="stat text-4xl">{rating.elo}</span><span className="eyebrow">Elo</span></span>
            <span className="mt-1 text-xs text-ink-faint">{rating.wins}–{rating.losses} · {rating.games_played} {rating.games_played === 1 ? "debate" : "debates"}</span>
          </Link>
        </li>;
      })}
    </ol>
  );
}

export default function Leaderboards() {
  const router = useRouter();
  const [catalog, setCatalog] = useState<Ladder[] | null>(null);
  const [selected, setSelected] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [failedAttempt, setFailedAttempt] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api("/v1/ladders", controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        const ladders = parseLadders(data);
        setCatalog(ladders);
        setSelected((previous) => previous || (ladders.find(({ kind }) => kind === "cloud")?.slug ?? ""));
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) router.replace("/login");
        else setFailedAttempt(attempt);
      });
    return () => controller.abort();
  }, [attempt, router]);

  const ladder = catalog?.find(({ slug }) => slug === selected) ?? catalog?.[0];
  const failed = failedAttempt === attempt;

  return (
    <>
      <PageHeader id="leaderboards-title" eyebrow="Rankings" title="Leaderboards"
        description="The top 50 ranked players on each ladder. Provided models share one ladder and your own models share the other. Players are ranked after 3 placement debates."
        actions={catalog && catalog.length > 1 && <div role="group" aria-label="Ladder" className="flex gap-1 rounded-control border border-line bg-inset p-1">
          {catalog.map((item) => <button key={item.slug} type="button" aria-pressed={item.slug === ladder?.slug} onClick={() => setSelected(item.slug)}
            className={`h-10 rounded-[calc(var(--radius-control)-4px)] px-4 text-sm font-semibold transition-colors duration-(--duration-fast) focus-ring ${item.slug === ladder?.slug ? "bg-surface-raised text-ink shadow-button" : "text-ink-muted hover:text-ink"}`}>
            {item.kind === "byom" ? "BYOM / BYOK" : "Provided models"}
          </button>)}
        </div>} />
      {ladder ? <StandingsTable key={ladder.slug} ladder={ladder} />
        : failed ? <ErrorState message="Couldn’t load arenas." onRetry={() => setAttempt((value) => value + 1)} />
        : catalog ? <EmptyState title="No arenas available." />
        : <Skeleton label="Loading arenas…" variant="block" />}
    </>
  );
}
