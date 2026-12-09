import type { CSSProperties, ReactNode } from "react";
import { tierFrame, type FrameStyle } from "../lib/leagues";
import type { Tier } from "../lib/protocol";
import Avatar from "./avatar";
import LeagueBadge, { BadgeArt, GOLD_TRIM, STAR, badgeColors, useSvgId } from "./league-badge";

// An avatar in its equipped frame (US9), with the league badge sitting on the bottom edge.
// The frame adds a tenth of the avatar's size on every side, so the whole is 1.2 × `size` wide.
// Frames are drawn on a 120-unit square around a 100-unit avatar centered at (60, 60).

const C = 60;

function Ring({ r, className, width, dash, style }: { r: number; className: string; width: number; dash?: string; style?: CSSProperties }) {
  return <circle cx={C} cy={C} r={r} fill="none" className={className} strokeWidth={width} strokeDasharray={dash} strokeLinecap="round" style={style} />;
}

// Starters: one owned by everyone from the start, simple rings with a little life.
function Starter({ id }: { id: string }) {
  switch (id) {
    case "frame.ember":
      return <>
        <g className="lf-spin" style={{ "--lf-turn": "30s", transformOrigin: "60px 60px" } as CSSProperties}>
          <Ring r={54.5} className="stroke-accent" width={3.4} dash="26 7.4" />
        </g>
        <Ring r={51.6} className="stroke-accent-ink" width={1} style={{ opacity: 0.7 }} />
      </>;
    case "frame.sky":
      return <>
        <Ring r={54} className="stroke-side-pro" width={3} />
        <g className="lf-spin" style={{ "--lf-turn": "40s", transformOrigin: "60px 60px" } as CSSProperties}>
          <Ring r={57.8} className="stroke-side-pro" width={1} dash="40 20" style={{ opacity: 0.55 }} />
        </g>
      </>;
    case "frame.sun":
      return <>
        <Ring r={53.4} className="stroke-gold" width={2.4} />
        <g className="lf-spin stroke-gold" style={{ "--lf-turn": "48s", transformOrigin: "60px 60px" } as CSSProperties} strokeWidth={1.8} strokeLinecap="round">
          {Array.from({ length: 16 }, (_, i) => <line key={i} x1={C} y1={C - 55.8} x2={C} y2={C - (i % 2 ? 57.6 : 59.4)} transform={`rotate(${i * 22.5} ${C} ${C})`} />)}
        </g>
      </>;
    case "frame.dashed":
      return <g className="lf-spin" style={{ "--lf-turn": "60s", transformOrigin: "60px 60px" } as CSSProperties}>
        <Ring r={54} className="stroke-ink-muted" width={2.6} dash="5 5.6" />
      </g>;
    case "frame.twin":
      return <>
        <Ring r={52.6} className="stroke-side-pro" width={2} />
        <Ring r={56.6} className="stroke-side-con" width={2} />
      </>;
    default: // frame.plain, or a frame this version doesn't know
      return <Ring r={53.2} className="stroke-line-strong" width={2.4} />;
  }
}

// Tier frames: a metal band, a band with the tier's crest on top, or a breathing aura with orbiting sparks.
function TierFrame({ tier, style, id }: { tier: Tier; style: FrameStyle; id: string }) {
  const p = badgeColors(tier);
  const edge = tier === "champion" ? GOLD_TRIM : p.lo;
  const metal = `url(#fm-${id})`;
  const band = style === "aura" ? 2.6 : style === "crest" ? 4.4 : 6;
  return <>
    <defs>
      <linearGradient id={`fm-${id}`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor={p.hi} /><stop offset=".5" stopColor={p.mid} /><stop offset="1" stopColor={p.lo} /></linearGradient>
      <radialGradient id={`fa-${id}`}>
        <stop offset=".74" stopColor={p.mid} stopOpacity="0" /><stop offset=".86" stopColor={p.hi} stopOpacity=".9" /><stop offset="1" stopColor={p.mid} stopOpacity="0" />
      </radialGradient>
    </defs>
    {style === "aura" && <circle className="lf-breathe" cx={C} cy={C} r={60} fill={`url(#fa-${id})`} style={{ transformOrigin: "60px 60px" }} />}
    <circle cx={C} cy={C} r={54.5} fill="none" stroke={metal} strokeWidth={band} />
    {style === "aura" && <circle cx={C} cy={C} r={58.6} fill="none" stroke={metal} strokeWidth={1} strokeDasharray="2 4" strokeLinecap="round" />}
    {style !== "aura" && <>
      <circle cx={C} cy={C} r={54.5 - band / 2} fill="none" stroke={edge} strokeWidth={0.8} />
      <circle cx={C} cy={C} r={54.5 + band / 2} fill="none" stroke={edge} strokeWidth={0.8} />
    </>}
    {/* A highlight that travels around the band. */}
    <g className="lf-spin" style={{ "--lf-turn": style === "band" ? "7s" : "10s", transformOrigin: "60px 60px" } as CSSProperties}>
      <circle cx={C} cy={C} r={54.5} fill="none" stroke="white" strokeOpacity=".6" strokeWidth={band} strokeDasharray="12 330" strokeLinecap="round" />
    </g>
    {style === "aura" && <g className="lf-spin" style={{ "--lf-turn": "16s", transformOrigin: "60px 60px" } as CSSProperties}>
      {[0, 130, 250].map((deg, i) => <g key={deg} transform={`rotate(${deg} ${C} ${C}) translate(${C} ${C - 57.5})`}>
        <path className="lb-spark" d={STAR} fill="white" style={{ "--lb-cycle": "3.2s", animationDelay: `${i * 1.05}s` } as CSSProperties} />
      </g>)}
    </g>}
    {style === "crest" && <svg x={44} y={-4} width={32} height={32} viewBox="-4 -4 72 72" overflow="visible">
      <BadgeArt tier={tier} size={32} id={`fc-${id}`} />
    </svg>}
  </>;
}

export default function AvatarFrame({ name, url, size, frame, league = null, ring, badgeLabel = true, children }: {
  name: string; url: string | null; size: number; frame: string | null; league?: Tier | null; ring?: string;
  // The badge's own label; false when the league is named in text nearby.
  badgeLabel?: boolean; children?: ReactNode;
}) {
  const id = useSvgId();
  const pad = Math.round(size * 0.1);
  const outer = size + pad * 2;
  const tier = tierFrame(frame);
  const badge = Math.round(Math.min(44, Math.max(18, size * 0.36)));
  return (
    <span className="relative inline-block shrink-0 align-middle" style={{ width: outer, height: outer, padding: pad, marginBottom: league ? badge * 0.35 : 0 }}>
      <Avatar name={name} url={url} size={size} ring={ring} />
      <svg aria-hidden="true" viewBox="0 0 120 120" width={outer} height={outer} className="pointer-events-none absolute inset-0 overflow-visible">
        {tier ? <TierFrame tier={tier.tier} style={tier.style} id={id} /> : <Starter id={frame ?? "frame.plain"} />}
      </svg>
      {league && <span className="absolute left-1/2 -translate-x-1/2" style={{ bottom: -badge * 0.4 }}>
        <LeagueBadge tier={league} size={badge} label={badgeLabel} />
      </span>}
      {children}
    </span>
  );
}
