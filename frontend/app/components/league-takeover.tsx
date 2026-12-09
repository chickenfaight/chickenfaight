"use client";

import Link from "next/link";
import type { CSSProperties } from "react";
import { cosmeticKind, cosmeticName, TIER_FLOOR, TIER_LABEL, TIER_TEXT } from "../lib/leagues";
import type { Tier } from "../lib/protocol";
import AvatarFrame from "./avatar-frame";
import Button, { buttonClass } from "./button";
import LeagueBadge, { BadgeArt, STAR, badgeColors, useSvgId } from "./league-badge";
import Modal from "./modal";

// The full-screen moment after a result crosses a league boundary (US9). Promotion and a first
// placement land the new badge in a burst of sparks; a demotion puts the old badge under a spotlight,
// shatters it, and lets the lower one rise. Reduced motion skips straight to the final frame.

export type LeagueMoment =
  | { kind: "promotion" | "placement"; to: Tier; unlocks: string[] }
  | { kind: "demotion"; from: Tier; to: Tier };

type Player = { name: string; avatarUrl: string | null };

// Sparks thrown out from behind the landing badge: angle and distance.
const BURST = Array.from({ length: 16 }, (_, i) => ({ angle: i * 22.5 + (i % 2) * 9, distance: 150 + (i % 3) * 55, delay: 280 + (i % 4) * 40 }));

function Promotion({ moment, player, onClose }: { moment: Extract<LeagueMoment, { kind: "promotion" | "placement" }>; player: Player; onClose: () => void }) {
  const { to, unlocks } = moment;
  const color = badgeColors(to);
  const titles = unlocks.filter(id => cosmeticKind(id) === "title");
  const frames = unlocks.filter(id => cosmeticKind(id) === "frame");
  return <div className="relative flex h-full flex-col items-center justify-center overflow-y-auto px-gutter py-10 text-center">
    <div className="relative">
      <div aria-hidden="true" className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2">
        {/* Rays turning slowly behind the badge. */}
        <svg viewBox="-100 -100 200 200" className="lt-rays size-[min(110vw,720px)]">
          <defs><radialGradient id="lt-ray-fade"><stop offset=".15" stopColor={color.hi} stopOpacity=".32" /><stop offset="1" stopColor={color.mid} stopOpacity="0" /></radialGradient></defs>
          {Array.from({ length: 12 }, (_, i) => <path key={i} d="M0 0L-9 -100H9Z" fill="url(#lt-ray-fade)" transform={`rotate(${i * 30})`} />)}
        </svg>
        <svg viewBox="-200 -200 400 400" className="absolute inset-0 m-auto size-[400px] overflow-visible">
          {BURST.map(({ angle, distance, delay }, i) => <path key={i} d={STAR} className="lt-burst" fill={i % 3 === 0 ? "white" : color.hi}
            style={{ "--a": `${angle}deg`, "--d": `${-distance}px`, animationDelay: `${delay}ms`, transformOrigin: "0 0" } as CSSProperties} />)}
        </svg>
      </div>
      <div className="relative lt-land"><LeagueBadge tier={to} size={176} label={false} /></div>
    </div>
    <p className="eyebrow relative mt-8 text-ink lt-after [--after:500ms]">{moment.kind === "placement" ? "Placement complete" : "Promoted"}</p>
    <p className={`headline relative mt-2 text-7xl lt-after [--after:600ms] ${TIER_TEXT[to]}`}>{TIER_LABEL[to]}</p>
    <p className="relative mt-2 text-base text-ink-muted lt-after [--after:700ms]">
      {moment.kind === "placement" ? `You placed into the ${TIER_LABEL[to]} league.` : `You reached the ${TIER_LABEL[to]} league.`}
    </p>
    {unlocks.length > 0 && <div className="relative mt-8 w-full max-w-xl lt-after [--after:900ms]">
      <p className="eyebrow">Unlocked</p>
      <ul className="mt-3 flex flex-wrap justify-center gap-2">
        {titles.map(id => <li key={id} className="rounded-control border border-line-strong bg-surface px-3 py-2 text-sm font-semibold">{cosmeticName(id) ?? id} <span className="font-normal text-ink-faint">title</span></li>)}
      </ul>
      {frames.length > 0 && <ul className="mt-4 flex flex-wrap justify-center gap-4">
        {frames.map(id => <li key={id} className="flex flex-col items-center gap-1 text-xs text-ink-muted">
          <AvatarFrame name={player.name} url={player.avatarUrl} size={44} frame={id} />{cosmeticName(id) ?? id}
        </li>)}
      </ul>}
    </div>}
    <div className="relative mt-9 flex flex-wrap justify-center gap-3 lt-after [--after:1000ms]">
      <Button variant="primary" size="lg" autoFocus onClick={onClose}>Continue</Button>
      {unlocks.length > 0 && <Link href="/profile/me" className={buttonClass("secondary", "lg")}>Equip on your profile</Link>}
    </div>
  </div>;
}

// Shards of the old badge: wedges from the crack's center to an octagon around the plate.
const CRACK_CENTER: [number, number] = [33, 33];
const SHARDS = Array.from({ length: 8 }, (_, i) => {
  const corner = (k: number) => {
    const a = (k * 45 - 100) * Math.PI / 180;
    return [CRACK_CENTER[0] + Math.cos(a) * 60, CRACK_CENTER[1] + Math.sin(a) * 60];
  };
  const [a, b] = [corner(i), corner(i + 1)];
  const mid = ((i + 0.5) * 45 - 100) * Math.PI / 180;
  return {
    points: `${CRACK_CENTER.join(" ")} ${a.join(" ")} ${b.join(" ")}`,
    dx: Math.cos(mid) * 26, dy: 70 + Math.sin(mid) * 18 + (i % 3) * 14, r: (i % 2 ? 1 : -1) * (25 + i * 9), delay: 700 + (i % 4) * 45,
  };
});
const CRACKS = "M33 33L27 10M33 33L50 18M33 33L58 40M33 33L38 58M33 33L14 50M33 33L8 28M27 10L22 4M50 18L56 13M14 50L8 54";

// A sulking anime face in thin strokes: closed crying eyes, streaming tears, gloom lines, a sweat drop.
function SulkFace() {
  return <svg viewBox="0 0 200 200" className="size-[min(84vw,400px)]" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
    <g strokeWidth="2.5" className="text-side-pro">{[64, 80, 96, 112, 128].map(x => <path key={x} d={`M${x} 18V${x % 32 ? 48 : 58}`} />)}</g>
    <g strokeWidth="5">
      <path d="M46 90L86 94" /><path d="M114 94L154 90" />
      <path d="M62 98V146M72 98V138" strokeWidth="3.5" className="text-side-pro" />
      <path d="M128 98V138M138 98V146" strokeWidth="3.5" className="text-side-pro" />
      <path d="M80 160Q90 150 100 158Q110 150 120 160" strokeWidth="4" />
    </g>
    <path d="M168 54C176 66 178 74 172 79C166 84 158 78 160 70C161 65 164 60 168 54Z" strokeWidth="3" className="text-side-pro" />
  </svg>;
}

function Demotion({ moment, onClose }: { moment: Extract<LeagueMoment, { kind: "demotion" }>; onClose: () => void }) {
  const id = useSvgId();
  const { from, to } = moment;
  return <div className="relative flex h-full flex-col items-center justify-center overflow-y-auto px-gutter py-10 text-center">
    <div className="relative grid size-44 place-items-center">
      {/* The spotlight: a soft cone from above the screen onto the badge, and the pool of light it makes. */}
      <div aria-hidden="true" className="lt-spotlight pointer-events-none absolute -bottom-6 left-1/2 h-[100dvh] w-[min(90vw,520px)] -translate-x-1/2 origin-top"
        style={{ clipPath: "polygon(42% 0, 58% 0, 100% 100%, 0 100%)", background: "radial-gradient(ellipse 60% 85% at 50% 100%, oklch(1 0 0 / 0.16), oklch(1 0 0 / 0.04) 70%, transparent)", filter: "blur(6px)" }} />
      <div aria-hidden="true" className="lt-spotlight pointer-events-none absolute -bottom-12 left-1/2 h-12 w-[min(90vw,520px)] -translate-x-1/2 rounded-full"
        style={{ background: "radial-gradient(closest-side, oklch(1 0 0 / 0.14), transparent)" }} />
      {/* The old badge trembles, cracks, and falls apart. */}
      <svg aria-hidden="true" viewBox="-4 -4 72 72" className="lt-tremble absolute inset-0 size-44 overflow-visible">
        <defs>{SHARDS.map((shard, i) => <clipPath key={i} id={`sh-${id}-${i}`}><polygon points={shard.points} /></clipPath>)}</defs>
        {SHARDS.map((shard, i) => <g key={i} className="lt-shard" clipPath={`url(#sh-${id}-${i})`}
          style={{ "--dx": `${shard.dx}px`, "--dy": `${shard.dy}px`, "--r": `${shard.r}deg`, "--delay": `${shard.delay}ms` } as CSSProperties}>
          <BadgeArt tier={from} size={0} id={`${id}-${i}`} />
        </g>)}
        <path d={CRACKS} className="lt-crack" stroke="oklch(0.15 0.01 275)" strokeWidth="1.3" fill="none" strokeLinecap="round" />
      </svg>
      <div className="lt-after [--after:1.9s]"><LeagueBadge tier={to} size={150} label={false} /></div>
      <div aria-hidden="true" className="lt-sulk pointer-events-none absolute left-1/2 top-1/2 -ml-[min(42vw,200px)] -mt-[min(42vw,200px)] text-ink"><SulkFace /></div>
    </div>
    <p className="eyebrow relative mt-14 text-loss lt-after [--after:2.1s]">Demoted</p>
    <p className={`headline relative mt-2 text-7xl lt-after [--after:2.2s] ${TIER_TEXT[to]}`}>{TIER_LABEL[to]}</p>
    <p className="relative mt-2 max-w-md text-base text-ink-muted lt-after [--after:2.3s]">
      You dropped out of {TIER_LABEL[from]}. Climb back to {TIER_FLOOR[from]} Elo to return. Your titles and frames stay unlocked.
    </p>
    <div className="relative mt-9 lt-after [--after:2.4s]"><Button variant="primary" size="lg" autoFocus onClick={onClose}>Continue</Button></div>
  </div>;
}

export default function LeagueTakeover({ moment, player, onClose }: { moment: LeagueMoment | null; player: Player; onClose: () => void }) {
  const title = moment === null ? "" : moment.kind === "demotion" ? `Demoted to ${TIER_LABEL[moment.to]}`
    : moment.kind === "placement" ? `Placed in ${TIER_LABEL[moment.to]}` : `Promoted to ${TIER_LABEL[moment.to]}`;
  const unlocked = moment && moment.kind !== "demotion" && moment.unlocks.length
    ? `Unlocked: ${moment.unlocks.map(id => cosmeticName(id) ?? id).join(", ")}.` : undefined;
  return <Modal open={moment !== null} takeover title={title} description={unlocked} onClose={onClose}>
    {moment?.kind === "demotion" ? <Demotion moment={moment} onClose={onClose} />
      : moment ? <Promotion moment={moment} player={player} onClose={onClose} /> : null}
  </Modal>;
}
