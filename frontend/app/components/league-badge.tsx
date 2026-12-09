import { useId, type CSSProperties, type ReactNode } from "react";
import { TIER_LABEL } from "../lib/leagues";
import type { Tier } from "../lib/protocol";

// League badges (US9): a metal plate per tier with a bird that grows up the ladder, from an egg in
// Bronze to an eagle in Champion. Every badge has a passing sheen; higher tiers add sparkles, a glow,
// and for Champion a slow iridescent wash. Drawn on a 64-unit plate; effects show from 40 px up.

type Palette = { hi: string; mid: string; lo: string; glyph: string; cycle: number };

const PALETTE: Record<Tier, Palette> = {
  bronze: { hi: "oklch(0.86 0.08 65)", mid: "oklch(0.67 0.11 52)", lo: "oklch(0.44 0.08 42)", glyph: "oklch(0.32 0.05 40)", cycle: 7 },
  silver: { hi: "oklch(0.98 0.004 260)", mid: "oklch(0.81 0.016 260)", lo: "oklch(0.54 0.02 260)", glyph: "oklch(0.3 0.02 260)", cycle: 6.5 },
  gold: { hi: "oklch(0.96 0.1 98)", mid: "oklch(0.83 0.15 86)", lo: "oklch(0.6 0.13 66)", glyph: "oklch(0.34 0.07 60)", cycle: 5.5 },
  platinum: { hi: "oklch(0.96 0.045 190)", mid: "oklch(0.79 0.09 195)", lo: "oklch(0.5 0.08 218)", glyph: "oklch(0.27 0.05 222)", cycle: 5 },
  diamond: { hi: "oklch(0.96 0.05 225)", mid: "oklch(0.76 0.13 252)", lo: "oklch(0.47 0.17 284)", glyph: "oklch(0.25 0.08 280)", cycle: 4.5 },
  champion: { hi: "oklch(0.74 0.2 27)", mid: "oklch(0.58 0.22 22)", lo: "oklch(0.36 0.14 18)", glyph: "oklch(0.92 0.12 90)", cycle: 4.5 },
};
export const GOLD_TRIM = "oklch(0.88 0.13 88)";
const GOLD_EDGE = "oklch(0.55 0.11 70)";

function shield(top: number, w: number, bottom: number) {
  return `M32 ${top}L${32 + w} ${top + 5}V${top + 20}C${32 + w} ${top + 35} ${32 + w * 0.45} ${bottom - 6} 32 ${bottom}C${32 - w * 0.45} ${bottom - 6} ${32 - w} ${top + 35} ${32 - w} ${top + 20}V${top + 5}Z`;
}

export const PLATE: Record<Tier, string> = {
  bronze: "M32 5A27 27 0 1 1 31.99 5Z",
  silver: shield(5, 23, 60),
  gold: shield(7, 19, 58),
  platinum: "M32 4L56 18V46L32 60L8 46V18Z",
  diamond: "M17 8H47L61 24L32 60L3 24Z",
  champion: shield(14, 18, 60),
};

// Where the bird sits on each plate: center x, center y, scale of its 24-unit box.
const GLYPH_AT: Record<Tier, [number, number, number]> = {
  bronze: [32, 32.5, 1.15], silver: [32, 33, 1.1], gold: [32, 32, 1], platinum: [32, 32, 1.12], diamond: [32, 30, 1.05], champion: [32, 37, 0.92],
};

// Birds on a 24-unit box, filled with the glyph color; `detail` cuts eyes and lines in the plate color.
function Bird({ tier, detail }: { tier: Tier; detail: string }) {
  const line = { fill: "none", stroke: detail, strokeLinecap: "round", strokeLinejoin: "round" } as const;
  switch (tier) {
    case "bronze": // egg, cracking
      return <>
        <path d="M12 2C17 2 20 9 20 14.5C20 19.2 16.4 22 12 22C7.6 22 4 19.2 4 14.5C4 9 7 2 12 2Z" />
        <path d="M4.6 12.6L8 10.8L10.2 13.8L13 10.6L15.4 13.8L19.4 11.6" {...line} strokeWidth={1.4} />
      </>;
    case "silver": // chick, hatching
      return <>
        <circle cx="12" cy="9.4" r="5.6" /><path d="M16.8 8.4L20.6 9.7L16.8 11Z" /><circle cx="13.9" cy="8.3" r="1" fill={detail} />
        <path d="M4 14.2L6.8 12.4L9.2 15.1L12 12.2L14.8 15.1L17.2 12.4L20 14.2C20 19.2 16.4 22 12 22C7.6 22 4 19.2 4 14.2Z" />
      </>;
    case "gold": // hen
      return <>
        <path d="M2.8 6.4C4.4 9 6 10.4 8.4 10.4C10.6 10.4 12.2 9.2 13 7.2C13.4 5.2 14.6 3.8 16.4 3.8C18.2 3.8 19.2 5 19.3 6.6L21.8 7.6L19.3 8.7C19.9 11 20.2 13.6 19.2 16.2C17.8 19.8 14.4 21.6 10.6 21.6C6.4 21.6 3.4 18.6 3.2 14.2C3.1 11.4 3.2 8.8 2.8 6.4Z" />
        <path d="M14.6 4.2C14.4 2.5 15.6 1.9 16.3 3C16.6 1.6 18.1 1.6 18.2 3C19.1 2.6 19.8 3.6 19 4.6Z" />
        <path d="M19.3 8.8C20.1 9.7 20 11 19 11.1C18.5 10.4 18.6 9.4 19.3 8.8Z" />
        <circle cx="17" cy="5.9" r="0.85" fill={detail} />
        <path d="M7.6 14C9.4 16.6 12.6 16.8 15 14.6" {...line} strokeWidth={1.3} />
      </>;
    case "platinum": // rooster
      return <>
        <path d="M9.6 11.6C6.6 11 3.6 8.6 2.8 4.6C4.6 6.8 6.6 7.8 8.8 8.2C6.8 6.6 5.6 4.2 5.8 1.8C7.4 4.6 9.4 6.4 11.4 7.2Z" />
        <path d="M9 12.6C5.6 13.2 3 11.6 1.6 9.4C3.6 10.2 5.6 10.4 7.6 10Z" />
        <path d="M10.2 8C11.6 9.4 12.6 9.2 13.4 7.4C13.6 5.2 14.8 3.6 16.6 3.6C18.4 3.6 19.4 4.8 19.5 6.4L22 7.4L19.5 8.6C20 10.6 19.8 13 18.6 15C17.4 17 15.6 18.2 13.4 18.6C10.4 19 8 17.2 7.8 14C7.7 11.6 8.6 9.4 10.2 8Z" />
        <path d="M14.4 4.1C14 1.6 15.6 0.8 16.3 2.4C16.7 0.6 18.6 0.7 18.6 2.5C19.8 2 20.6 3.6 19.4 4.6Z" />
        <path d="M19.4 8.8C20.4 10 20.2 11.7 19 11.8C18.4 10.9 18.5 9.6 19.4 8.8Z" />
        <circle cx="17.2" cy="5.8" r="0.85" fill={detail} />
        <path d="M11.6 18.4L11 22.4M15 18.2L15.6 22.4M9.8 22.4H12.4M14.4 22.4H17" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round" />
      </>;
    case "diamond": // hawk
      return <>
        <path d="M3 23C3 17 4 12.6 6.2 9.6C8.2 6 11.4 4 14.6 4.2C16.8 4.3 18.6 5.2 20 6.6C21.6 8.2 22.6 10 22.6 12C22.6 13 22.1 13.9 21.2 14.2C21.5 13.2 21.2 12.3 20.2 11.9C19.4 12.4 18.4 12.6 17.2 12.4C16.4 15.6 16.6 19.6 18.6 23Z" />
        <path d="M18 7.4C19.5 8.6 20.2 10.2 20.2 11.9C19.2 11.5 18.2 11.7 17.2 12.4" {...line} strokeWidth={1.1} />
        <circle cx="14.4" cy="8.6" r="1.2" fill={detail} />
        <path d="M11.2 7.2L17 7.8" {...line} strokeWidth={1.3} />
        <path d="M6.6 15L8.8 16.6L11 15M7 19.2L9.2 20.8L11.4 19.2" {...line} strokeWidth={1.1} />
      </>;
    case "champion": // eagle
      return <>
        <path d="M9.6 9.6C7.6 9.4 5.6 8.4 4 6.6L1 2.6C1 5.2 1.6 7 2.6 8.4L0.4 7.6C1 9.8 2.2 11.2 3.8 11.8L1.4 12C2.8 14 5 15 7.6 15L8.8 14.2Z" />
        <path d="M14.4 9.6C16.4 9.4 18.4 8.4 20 6.6L23 2.6C23 5.2 22.4 7 21.4 8.4L23.6 7.6C23 9.8 21.8 11.2 20.2 11.8L22.6 12C21.2 14 19 15 16.4 15L15.2 14.2Z" />
        <path d="M9.2 9C9.2 7 10.4 6 12 6C13.6 6 14.8 7 14.8 9L15.6 15.2C15.6 17.6 14 19.4 12 19.8C10 19.4 8.4 17.6 8.4 15.2Z" />
        <circle cx="12" cy="4.4" r="2.5" /><path d="M14 3.6C15.4 3.6 16.6 4.3 16.8 5.6L15.6 5.2L14.2 6.2Z" />
        <circle cx="12.9" cy="3.9" r="0.6" fill={detail} />
        <path d="M9.6 18.4L7.6 23L10.4 21.8L12 23.4L13.6 21.8L16.4 23L14.4 18.4Z" />
      </>;
  }
}

const GOLD_WING = "M13 19C8 17 4.5 14 2 11C2.4 15 3.8 18 6 20.4C4.4 20.6 3 20.4 1.8 20C3.2 23.6 6.4 26 10.4 26.6C8.8 27.4 7.2 27.6 5.8 27.4C8 30.4 11 31.6 13.6 31.4Z";
const MIRROR = "translate(64 0) scale(-1 1)";

// Champion's laurel: leaves along an arc of radius 26 around (32, 34), alternating out and in.
const LAUREL = (() => {
  const [cx, cy, r] = [32, 34, 26];
  const point = (deg: number) => [cx + Math.cos(deg * Math.PI / 180) * r, cy + Math.sin(deg * Math.PI / 180) * r].map(n => n.toFixed(1));
  const [x0, y0] = point(102);
  const [x1, y1] = point(220);
  const leaves = Array.from({ length: 6 }, (_, i) => {
    const deg = 108 + i * 21;
    const out = i % 2 === 0 ? 1 : -1;
    const angle = deg * Math.PI / 180;
    const x = (cx + Math.cos(angle) * (r + 2.6 * out)).toFixed(1);
    const y = (cy + Math.sin(angle) * (r + 2.6 * out)).toFixed(1);
    return { x, y, rotate: `rotate(${(deg + 90 - 35 * out).toFixed(0)} ${x} ${y})` };
  });
  return { stem: `M${x0} ${y0}A${r} ${r} 0 0 1 ${x1} ${y1}`, leaves };
})();

function Laurel() {
  const half = <>
    <path d={LAUREL.stem} fill="none" stroke={GOLD_TRIM} strokeWidth={1.4} strokeLinecap="round" />
    {LAUREL.leaves.map(leaf => <ellipse key={`${leaf.x},${leaf.y}`} cx={leaf.x} cy={leaf.y} rx="1.7" ry="3.8" transform={leaf.rotate} />)}
  </>;
  return <>
    <g fill={GOLD_TRIM} stroke={GOLD_EDGE} strokeWidth={0.6}>{half}<g transform={MIRROR}>{half}</g></g>
    <path d="M20.5 13L22 4.5L27 9L32 2.5L37 9L42 4.5L43.5 13Z" fill={GOLD_TRIM} stroke={GOLD_EDGE} strokeWidth={0.8} strokeLinejoin="round" />
    <circle cx="32" cy="2.8" r="1.4" fill={GOLD_TRIM} />
  </>;
}

const SPARKS: Record<Tier, [number, number][]> = {
  bronze: [], silver: [[50, 14]], gold: [[51, 13], [14, 44]], platinum: [[50, 12], [13, 46]],
  diamond: [[54, 18], [12, 14], [47, 44]], champion: [[56, 22], [9, 30], [48, 52], [18, 50]],
};
export const STAR = "M0 -4.5C.5 -.5 .5 -.5 4.5 0C.5 .5 .5 .5 0 4.5C-.5 .5 -.5 .5 -4.5 0C-.5 -.5 -.5 -.5 0 -4.5Z";
const GLOWS: Tier[] = ["platinum", "diamond", "champion"];

// The plate and bird alone, in 64-unit coordinates, for frames and takeovers to place.
export function BadgeArt({ tier, size, phase = 0, id }: { tier: Tier; size: number; phase?: number; id: string }) {
  const p = PALETTE[tier];
  const [gx, gy, gs] = GLYPH_AT[tier];
  const big = size >= 40;
  const champion = tier === "champion";
  const url = (name: string) => `url(#${name}-${id})`;
  return <>
    <defs>
      <linearGradient id={`g-${id}`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor={p.hi} /><stop offset=".5" stopColor={p.mid} /><stop offset="1" stopColor={p.lo} /></linearGradient>
      <linearGradient id={`s-${id}`} x1="0" x2="1"><stop offset="0" stopColor="white" stopOpacity="0" /><stop offset=".5" stopColor="white" stopOpacity=".75" /><stop offset="1" stopColor="white" stopOpacity="0" /></linearGradient>
      <radialGradient id={`r-${id}`}><stop offset="0" stopColor={p.mid} stopOpacity=".9" /><stop offset="1" stopColor={p.mid} stopOpacity="0" /></radialGradient>
      {champion && <linearGradient id={`i-${id}`} x1="0" x2="1">
        {["oklch(0.7 0.2 20)", "oklch(0.75 0.18 350)", "oklch(0.85 0.14 70)", "oklch(0.75 0.18 350)", "oklch(0.7 0.2 20)"].map((color, i) => <stop key={i} offset={i / 4} stopColor={color} />)}
      </linearGradient>}
      <clipPath id={`c-${id}`}><path d={PLATE[tier]} /></clipPath>
    </defs>
    {GLOWS.includes(tier) && big && <circle className="lb-glow" cx="32" cy="32" r="36" fill={url("r")} />}
    {tier === "gold" && <>
      <path d={GOLD_WING} fill={url("g")} stroke={p.lo} strokeWidth={1} />
      <path d={GOLD_WING} transform={MIRROR} fill={url("g")} stroke={p.lo} strokeWidth={1} />
    </>}
    {champion && <Laurel />}
    <path d={PLATE[tier]} fill={url("g")} stroke={champion ? GOLD_TRIM : p.lo} strokeWidth={champion ? 2 : 1.6} strokeLinejoin="round" />
    <path d={PLATE[tier]} transform="translate(32 32) scale(.84) translate(-32 -32)" fill="none" stroke={p.hi} strokeOpacity=".55" strokeWidth={1.2} strokeLinejoin="round" />
    {tier === "diamond" && <path d="M5 24H59M17 8L24 24L32 8L40 24L47 8" fill="none" stroke={p.hi} strokeOpacity=".5" strokeWidth={0.9} strokeLinejoin="round" />}
    <g clipPath={url("c")}>
      {champion && <rect className="lb-iris" x="0" y="0" width="128" height="64" fill={url("i")} opacity=".22" style={{ mixBlendMode: "overlay" }} />}
      <g transform={`translate(${gx - 12 * gs} ${gy - 12 * gs}) scale(${gs})`} fill={p.glyph} color={p.glyph}><Bird tier={tier} detail={p.mid} /></g>
      <g transform="rotate(20)"><rect className="lb-sheen" x="-10" y="-40" width="16" height="150" fill={url("s")} style={{ animationDelay: `${-phase}s` }} /></g>
    </g>
    {big && SPARKS[tier].map(([x, y], i) => <g key={i} transform={`translate(${x} ${y})`}>
      <path className="lb-spark" d={STAR} fill="white" style={{ animationDelay: `${(i * 0.9 - phase).toFixed(2)}s` }} />
    </g>)}
  </>;
}

// A unique, url()-safe ID per badge (React's IDs contain characters SVG references dislike).
export function useSvgId(): string {
  return useId().replace(/[^a-zA-Z0-9_-]/g, "");
}

// `label` false: decorative, because the league is named in text beside it. `phase` staggers the
// sheen between badges shown together.
export default function LeagueBadge({ tier, size = 24, label = true, phase = 0, className = "", children }: {
  tier: Tier; size?: number; label?: boolean; phase?: number; className?: string; children?: ReactNode;
}) {
  const id = useSvgId();
  const accessible = label ? { role: "img", "aria-label": `${TIER_LABEL[tier]} league` } : { "aria-hidden": true };
  return (
    <svg viewBox="-4 -4 72 72" width={size} height={size} {...accessible} className={`shrink-0 overflow-visible ${className}`}
      style={{ "--lb-cycle": `${PALETTE[tier].cycle}s` } as CSSProperties}>
      <BadgeArt tier={tier} size={size} phase={phase} id={id} />
      {children}
    </svg>
  );
}

export function badgeColors(tier: Tier): Palette {
  return PALETTE[tier];
}
