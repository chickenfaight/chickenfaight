import { SIDE_BORDER, SIDE_LABEL, SIDE_TEXT, eloChangeColor, signed } from "../lib/matches";
import { TIER_LABEL } from "../lib/leagues";
import { DEFAULT_GAME, formatSideLabel, type Side, type Tier } from "../lib/protocol";
import AvatarFrame from "./avatar-frame";
import CountUp from "./count-up";
import LeagueBadge from "./league-badge";

export type FaceOffPlayer = {
  side: Side | null;
  name: string;
  tag: string | null;
  avatarUrl: string | null;
  you: boolean;
  // Elo going in, and after the match once a result changed it.
  elo: number | null;
  eloAfter?: number | null;
  winner?: boolean;
  // League on this ladder (null while placing), equipped title name, and avatar frame ID.
  league?: Tier | null;
  title?: string | null;
  frame?: string | null;
};

type Presentation = "compact" | "intro";

// One corner of the face-off. `align` mirrors the right-hand player.
function Corner({ player, align, presentation, game }: { player: FaceOffPlayer; align: "left" | "right"; presentation?: Presentation; game: string }) {
  const right = align === "right";
  const compact = presentation === "compact";
  const intro = presentation === "intro";
  const change = player.elo !== null && player.eloAfter != null ? player.eloAfter - player.elo : null;
  const layout = intro
    ? `flex-col gap-2 text-center animate-match-corner sm:gap-5 ${right ? "[--match-entry-offset:32px] sm:flex-row-reverse sm:text-right" : "[--match-entry-offset:-32px] sm:flex-row sm:text-left"}`
    : `${compact ? "gap-2" : "gap-3 sm:gap-4"} ${right ? "flex-row-reverse text-right" : ""}`;
  const statsAlignment = intro ? `justify-center ${right ? "sm:justify-end" : "sm:justify-start"}` : right ? "justify-end" : "";
  return (
    <div className={`flex min-w-0 items-center ${layout}`}>
      <AvatarFrame name={player.name} url={player.avatarUrl} size={intro ? 64 : compact ? 32 : 52} frame={player.frame ?? null}
        league={compact ? null : player.league ?? null} badgeLabel={false} ring={player.side ? `border-2 ${SIDE_BORDER[player.side]}` : undefined} />
      <div className="min-w-0">
        {!compact && <p className="eyebrow">{player.you ? "You" : "Opponent"}{player.winner && <span className="ml-2 text-gold">Winner</span>}</p>}
        <p className={`flex items-center gap-1.5 font-bold ${right ? "flex-row-reverse" : ""} ${intro ? `mt-1 wrap-anywhere text-lg sm:text-xl ${right ? "sm:flex-row-reverse" : "sm:flex-row"} max-sm:justify-center max-sm:flex-row` : compact ? "text-sm" : "mt-1 text-lg"}`} title={player.name}>
          <span className={intro ? "min-w-0" : "min-w-0 truncate"}>{player.name}</span>
          {compact && player.league && <LeagueBadge tier={player.league} size={16} />}
        </p>
        {!compact && player.title && <p className="text-xs font-semibold text-accent-ink">{player.title}</p>}
        {!compact && player.league && <span className="sr-only">{TIER_LABEL[player.league]} league</span>}
        {compact ? <p className="mt-0.5 text-xs text-ink-muted">{player.you ? "You" : "Opponent"}{player.elo !== null && <> · {player.elo} Elo</>}</p> :
        <p className={`mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1 ${statsAlignment}`}>
          {player.side && <span className={`stat rounded-control border px-2 py-0.5 text-sm ${SIDE_TEXT[player.side]} ${SIDE_BORDER[player.side]}`}>{game === DEFAULT_GAME ? SIDE_LABEL[player.side] : formatSideLabel(player.side, game)}</span>}
          {player.elo !== null && (change === null
            ? <span className="text-sm text-ink-muted"><span className="stat text-xl text-ink">{player.elo}</span> Elo</span>
            : <span className="text-sm text-ink-muted">
                <span className="stat text-xl text-ink">
                  <CountUp from={player.elo} to={player.eloAfter!} />
                </span> Elo{" "}
                <CountUp from={0} to={change} format={signed} className={`stat text-lg ${eloChangeColor(change)}`} />
              </span>)}
        </p>}
      </div>
    </div>
  );
}

// Both players, with "you" on the left. The prompt view shows the assigned side beside the deadline.
export default function FaceOff({ you, opponent, presentation, label = "The matchup", game = DEFAULT_GAME }: {
  you: FaceOffPlayer; opponent: FaceOffPlayer; presentation?: Presentation; label?: string; game?: string;
}) {
  return (
    <section aria-label={label} className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3 sm:gap-8">
      <Corner player={you} align="left" presentation={presentation} game={game} />
      <span aria-hidden="true" className={`headline text-accent ${presentation === "intro" ? "text-4xl sm:text-5xl" : presentation === "compact" ? "text-xl" : "text-3xl"}`}>vs</span>
      <Corner player={opponent} align="right" presentation={presentation} game={game} />
    </section>
  );
}
