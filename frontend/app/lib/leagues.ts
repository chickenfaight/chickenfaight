// Leagues (PROTOCOL.md, "Leagues"): tier names, floors, colors, and the cosmetics catalogue's names.
// Mirrors backend/app/services/leagues.py; the server decides every league and unlock.
import type { Rating, Tier } from "./protocol";

export const TIER_LABEL: Record<Tier, string> = {
  bronze: "Bronze", silver: "Silver", gold: "Gold", platinum: "Platinum", diamond: "Diamond", champion: "Champion",
};

// The lowest Elo of each league.
export const TIER_FLOOR: Record<Tier, number> = {
  bronze: 0, silver: 925, gold: 1050, platinum: 1150, diamond: 1250, champion: 1400,
};

// Lowest to highest; type-only imports keep this file runnable in the Node unit tests.
const ORDER = Object.keys(TIER_FLOOR) as Tier[];

export const PLACEMENT_MATCHES = 3;

// Text in the league's metal, for names and dividers.
export const TIER_TEXT: Record<Tier, string> = {
  bronze: "text-bronze", silver: "text-silver", gold: "text-gold", platinum: "text-platinum", diamond: "text-diamond", champion: "text-champion",
};
export const TIER_BORDER: Record<Tier, string> = {
  bronze: "border-bronze", silver: "border-silver", gold: "border-gold", platinum: "border-platinum", diamond: "border-diamond", champion: "border-champion",
};

export const LADDER_LABEL: Record<string, string> = { "cloud-arena": "Provided model", "byom-arena": "BYOM / BYOK" };
export const LADDER_SLUGS = ["cloud-arena", "byom-arena"] as const;

export function tierRank(tier: Tier | null): number {
  return tier === null ? -1 : ORDER.indexOf(tier);
}

export function nextTier(tier: Tier): Tier | null {
  return ORDER[ORDER.indexOf(tier) + 1] ?? null;
}

// Points to the next league, or null at the top.
export function toNextTier(tier: Tier, elo: number): number | null {
  const next = nextTier(tier);
  return next === null ? null : Math.max(0, TIER_FLOOR[next] - elo);
}

// A short line on where a rating stands: placement, at risk, or progress to the next league.
export function leagueNote(rating: Pick<Rating, "league" | "league_at_risk" | "placement_left" | "elo">): string {
  if (rating.league === null) {
    const left = rating.placement_left;
    return left > 0 ? `Placing: ${left} more debate${left === 1 ? "" : "s"}` : "Unranked";
  }
  if (rating.league_at_risk) return "Demotion risk: one more result below the floor drops a league";
  const gap = toNextTier(rating.league, rating.elo);
  return gap === null ? "Top league" : `${gap} Elo to ${TIER_LABEL[nextTier(rating.league)!]}`;
}

// --- Cosmetics catalogue names (the server's IDs never change; see leagues.py) ---

const STARTER_TITLES: Record<string, string> = {
  "title.rookie": "Rookie", "title.debater": "Debater", "title.contrarian": "Contrarian",
  "title.devils-advocate": "Devil's Advocate", "title.wordsmith": "Wordsmith", "title.free-thinker": "Free Thinker",
};
export const STARTER_FRAMES = ["frame.plain", "frame.ember", "frame.sky", "frame.sun", "frame.dashed", "frame.twin"] as const;
const STARTER_FRAME_NAMES: Record<string, string> = {
  "frame.plain": "Plain", "frame.ember": "Ember", "frame.sky": "Sky", "frame.sun": "Sun", "frame.dashed": "Dashed", "frame.twin": "Twin",
};
export const FRAME_STYLES = ["band", "crest", "aura"] as const;
export type FrameStyle = typeof FRAME_STYLES[number];
const STYLE_LABEL: Record<FrameStyle, string> = { band: "Band", crest: "Crest", aura: "Aura" };

// A tier frame's parts, or null for a starter or unknown frame.
export function tierFrame(id: string | null): { tier: Tier; style: FrameStyle } | null {
  const match = id?.match(/^frame\.([a-z]+)\.([a-z]+)$/);
  if (!match) return null;
  const [, tier, style] = match;
  return (ORDER as string[]).includes(tier) && (FRAME_STYLES as readonly string[]).includes(style)
    ? { tier: tier as Tier, style: style as FrameStyle } : null;
}

// The display name of a title or frame ID, for unlock lists; null if unknown.
export function cosmeticName(id: string): string | null {
  if (id in STARTER_TITLES) return STARTER_TITLES[id];
  if (id in STARTER_FRAME_NAMES) return STARTER_FRAME_NAMES[id];
  const frame = tierFrame(id);
  if (frame) return `${TIER_LABEL[frame.tier]} ${STYLE_LABEL[frame.style]}`;
  const title = id.match(/^title\.(cloud|byom)\.([a-z]+)$/);
  if (title && (ORDER as string[]).includes(title[2])) {
    const [, ladder, tier] = title;
    if (tier === "champion") return ladder === "cloud" ? "Provided Model Champion" : "BYOM Champion";
    return `${TIER_LABEL[tier as Tier]} ${ladder === "cloud" ? "Debater" : "Builder"}`;
  }
  return null;
}

export function cosmeticKind(id: string): "title" | "frame" | null {
  return id.startsWith("title.") ? "title" : id.startsWith("frame.") ? "frame" : null;
}
