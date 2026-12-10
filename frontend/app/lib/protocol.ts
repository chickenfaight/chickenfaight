// `tag` is the permanent unique identifier (set once); `username` is the changeable display name.
// `email` is private and only returned to its owner in UserRead.
// `is_admin`: the backend lists this tag as an admin. It only decides what to show; admin routes check it again.
export type User = { id: string; tag: string | null; username: string | null; email: string | null; avatar_url: string | null; is_admin: boolean };

export type ArenaStats = { points: number; debates_played: number; wins: number; win_rate: number | null; recent_form: ("W" | "L")[] };

export function parseArenaStats(data: unknown): ArenaStats {
  if (!isObject(data)
    || ![data.points, data.debates_played, data.wins].every(value => typeof value === "number" && Number.isSafeInteger(value) && value >= 0)
    || (data.win_rate !== null && (typeof data.win_rate !== "number" || !Number.isFinite(data.win_rate) || data.win_rate < 0 || data.win_rate > 100))
    || !Array.isArray(data.recent_form) || data.recent_form.length > 5 || !data.recent_form.every(value => value === "W" || value === "L")) {
    throw new Error("Invalid arena stats");
  }
  return data as ArenaStats;
}

function optionalString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

export function parseUser(data: unknown): User {
  if (typeof data !== "object" || data === null || !("id" in data) || !("tag" in data) || !("username" in data)
    || typeof data.id !== "string"
    || !optionalString(data.tag) || !optionalString(data.username) || !("email" in data) || !optionalString(data.email)
    || !("avatar_url" in data) || !optionalString(data.avatar_url)) {
    throw new Error("Invalid user");
  }
  return { id: data.id, tag: data.tag, username: data.username, email: data.email, avatar_url: data.avatar_url, is_admin: "is_admin" in data && data.is_admin === true };
}

// What to call a player: their username, or their tag if they haven't set one.
export function displayName(user: { tag: string; username: string | null }): string {
  return user.username || user.tag;
}

// Mirrors the server's tag format rule; the server re-checks it and adds profanity and uniqueness checks.
export function tagFormatError(value: string): string | null {
  if (value.length < 3) return "Use at least 3 characters.";
  if (value.length > 24) return "Use 24 characters or fewer.";
  if (!/^[A-Za-z0-9_]+$/.test(value)) return "Use only letters, numbers, and underscores.";
  return null;
}

export type TagAvailability = { available: true } | { available: false; detail: string };

export function parseTagAvailability(data: unknown): TagAvailability {
  if (typeof data !== "object" || data === null || !("available" in data)) throw new Error("Invalid availability");
  if (data.available === true) return { available: true };
  if (data.available === false && "detail" in data && typeof data.detail === "string") {
    return { available: false, detail: data.detail };
  }
  throw new Error("Invalid availability");
}

export type Arena = { id: string; display_name: string; kind: "provided" | "byom"; provider_slug?: string | null; model_slug?: string | null };

export type GameOption = {
  id: string;
  name: string;
  description: string;
  side_names: [string, string];
  has_positions: boolean;
  topic_label: string;
  output_label: string;
};

export const DEFAULT_GAME = "Debate";

const FALLBACK_GAMES: Record<string, GameOption> = {
  Debate: {
    id: "Debate", name: "Debate", description: "Two AIs argue opposing sides of a topic.",
    side_names: ["pro", "con"], has_positions: true, topic_label: "Topic", output_label: "argument",
  },
  Poem: {
    id: "Poem", name: "Poem", description: "Two AIs write original poems on a shared theme.",
    side_names: ["Player 1", "Player 2"], has_positions: false, topic_label: "Theme", output_label: "poem",
  },
  "Historical Event Description": {
    id: "Historical Event Description", name: "Historical Event Description",
    description: "Two AIs describe a historical event with accuracy and style.",
    side_names: ["Player 1", "Player 2"], has_positions: false, topic_label: "Event", output_label: "description",
  },
  "Short Story": {
    id: "Short Story", name: "Short Story", description: "Two AIs craft short stories inspired by a shared theme.",
    side_names: ["Player 1", "Player 2"], has_positions: false, topic_label: "Theme", output_label: "story",
  },
  "Movie Summary": {
    id: "Movie Summary", name: "Movie Summary", description: "Two AIs summarize a movie with clarity and flair.",
    side_names: ["Player 1", "Player 2"], has_positions: false, topic_label: "Movie", output_label: "summary",
  },
};

export const DEFAULT_GAME_OPTIONS: GameOption[] = Object.values(FALLBACK_GAMES);

export function getGameMeta(game?: string | null): GameOption {
  if (!game) return FALLBACK_GAMES[DEFAULT_GAME];
  return FALLBACK_GAMES[game] ?? {
    id: game, name: game, description: "", side_names: ["Player 1", "Player 2"],
    has_positions: false, topic_label: "Topic", output_label: "response",
  };
}

export function formatSideLabel(side: Side, game?: string | null): string {
  const meta = getGameMeta(game);
  return side === "pro" ? meta.side_names[0] : meta.side_names[1];
}

export function parseGames(data: unknown): GameOption[] {
  if (!Array.isArray(data)) throw new Error("Invalid game list");
  const ids = new Set<string>();
  return data.map((item: unknown) => {
    if (!isObject(item) || typeof item.id !== "string" || !item.id.trim()
      || typeof item.name !== "string" || !item.name.trim()
      || typeof item.description !== "string"
      || !Array.isArray(item.side_names) || item.side_names.length !== 2
      || typeof item.side_names[0] !== "string" || typeof item.side_names[1] !== "string"
      || typeof item.has_positions !== "boolean"
      || typeof item.topic_label !== "string" || typeof item.output_label !== "string"
      || ids.has(item.id)) {
      throw new Error("Invalid game option");
    }
    ids.add(item.id);
    return {
      id: item.id, name: item.name, description: item.description,
      side_names: [item.side_names[0], item.side_names[1]],
      has_positions: item.has_positions, topic_label: item.topic_label, output_label: item.output_label,
    };
  });
}

export function parseArenas(data: unknown): Arena[] {
  if (!Array.isArray(data)) throw new Error("Invalid arena list");
  const ids = new Set<string>();
  return data.map((item: unknown) => {
    if (!isObject(item) || typeof item.id !== "string"
      || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(item.id)
      || typeof item.display_name !== "string" || !item.display_name.trim()
      || (item.kind !== "provided" && item.kind !== "byom") || ids.has(item.id)
      || (item.provider_slug !== undefined && !optionalString(item.provider_slug))
      || (item.model_slug !== undefined && !optionalString(item.model_slug))) {
      throw new Error("Invalid arena");
    }
    ids.add(item.id);
    return { id: item.id, display_name: item.display_name, kind: item.kind,
      ...(item.provider_slug !== undefined ? { provider_slug: item.provider_slug as string | null } : {}),
      ...(item.model_slug !== undefined ? { model_slug: item.model_slug as string | null } : {}) };
  });
}

export type QueueMode = "quick" | "model" | "daily" | "byom";
export type QueueInfo = {
  mode: QueueMode;
  game?: string;
  model_id: string | null;
  model_display_name: string | null;
  joined_at: string;
  elapsed_seconds: number;
  // When the player may post an asynchronous challenge instead; null where they can't (older servers omit it).
  async_available_at: string | null;
};

export type QueueStatus =
  | { status: "none" }
  | { status: "queued"; queue: QueueInfo | null }
  | { status: "matched"; match_id: string };

export function parseQueueStatus(data: unknown): QueueStatus {
  if (isObject(data)) {
    if (data.status === "none") return { status: "none" };
    if (data.status === "matched" && typeof data.match_id === "string" && data.match_id.trim()) {
      return { status: "matched", match_id: data.match_id };
    }
    if (data.status === "queued") {
      if (data.queue === undefined) return { status: "queued", queue: null };
      const queue = data.queue;
      if (isObject(queue)
        && (queue.mode === "quick" || queue.mode === "model" || queue.mode === "daily" || queue.mode === "byom")
        && (queue.game === undefined || typeof queue.game === "string")
        && optionalString(queue.model_id) && optionalString(queue.model_display_name)
        && typeof queue.joined_at === "string" && Number.isFinite(Date.parse(queue.joined_at))
        && typeof queue.elapsed_seconds === "number" && Number.isSafeInteger(queue.elapsed_seconds) && queue.elapsed_seconds >= 0) {
        return { status: "queued", queue: {
          mode: queue.mode,
          ...(typeof queue.game === "string" && queue.game.trim() ? { game: queue.game } : {}),
          model_id: queue.model_id, model_display_name: queue.model_display_name,
          joined_at: queue.joined_at, elapsed_seconds: queue.elapsed_seconds,
          async_available_at: typeof queue.async_available_at === "string" && Number.isFinite(Date.parse(queue.async_available_at)) ? queue.async_available_at : null,
        } };
      }
    }
  }
  throw new Error("Invalid queue status");
}

export type UserPublic = { id: string; tag: string; username: string | null; avatar_url: string | null };

function isObject(data: unknown): data is Record<string, unknown> {
  return typeof data === "object" && data !== null;
}

// Player listings and profiles only ever return tagged users, so `tag` is required here.
export function parseUserPublic(data: unknown): UserPublic {
  if (!isObject(data) || typeof data.id !== "string" || typeof data.tag !== "string"
    || !optionalString(data.username) || !optionalString(data.avatar_url)) {
    throw new Error("Invalid user");
  }
  return { id: data.id, tag: data.tag, username: data.username, avatar_url: data.avatar_url };
}

// A page of players, as returned by search and the friends list.
export type UserPage = { items: UserPublic[]; next_offset: number | null };

export function parseUserPage(data: unknown): UserPage {
  if (!isObject(data) || !Array.isArray(data.items)
    || !(data.next_offset === null || typeof data.next_offset === "number")) {
    throw new Error("Invalid user page");
  }
  return { items: data.items.map(parseUserPublic), next_offset: data.next_offset };
}

// Leagues (PROTOCOL.md, "Leagues"): null while placing.
export const TIERS = ["bronze", "silver", "gold", "platinum", "diamond", "champion"] as const;
export type Tier = typeof TIERS[number];
export function isTier(value: unknown): value is Tier { return typeof value === "string" && (TIERS as readonly string[]).includes(value); }
function tierOrNull(value: unknown): Tier | null { return isTier(value) ? value : null; }

export type Rating = {
  ladder: string; elo: number; games_played: number; wins: number; losses: number;
  league: Tier | null; peak_league: Tier | null; league_at_risk: boolean; placement_left: number;
};
// A pending friend request between the caller and a player: "sent" by the caller, or "received" from them.
export type FriendRequestState = "sent" | "received" | null;
// `title` is the equipped title's name; `frame` the equipped avatar frame's ID (drawn by `avatar-frame.tsx`).
export type UserProfile = UserPublic & { ratings: Rating[]; read_blocked: boolean; is_blocked: boolean; is_friend: boolean; friend_request: FriendRequestState; points: number; streak: number; rank: number | null; score_averages: ScoreAverages | null; title: string | null; frame: string | null; models: ProfileModel[] };

// Chickens (PROTOCOL.md, "Chickens"): each device model and saved endpoint has one.
export const CHICKEN_COLORS = ["sunny", "snow", "cocoa", "ember", "mint", "sky", "lilac", "night"] as const;
export const CHICKEN_SHAPES = ["round", "tall", "chonk", "tiny"] as const;
export const CHICKEN_HATS = ["none", "top", "cap", "crown", "party", "cowboy", "beanie", "flower"] as const;
export type Chicken = { color: typeof CHICKEN_COLORS[number]; shape: typeof CHICKEN_SHAPES[number]; hat: typeof CHICKEN_HATS[number] };
export const DEFAULT_CHICKEN: Chicken = { color: "sunny", shape: "round", hat: "none" };

// A cloud model's chicken in the arena: a robot in a color picked from `seed` (the player and side),
// so both players see the same one and it stays put for the whole debate.
export function robotChicken(seed: string): Chicken {
  let hash = 0;
  for (const char of seed) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return { color: CHICKEN_COLORS[hash % CHICKEN_COLORS.length], shape: "round", hat: "none" };
}

// Unknown values (a newer server) fall back to the default look rather than failing the whole response.
export function parseChicken(data: unknown): Chicken {
  if (!isObject(data)) return DEFAULT_CHICKEN;
  const pick = <T extends string>(values: readonly T[], value: unknown, fallback: T): T => values.includes(value as T) ? value as T : fallback;
  return { color: pick(CHICKEN_COLORS, data.color, "sunny"), shape: pick(CHICKEN_SHAPES, data.shape, "round"), hat: pick(CHICKEN_HATS, data.hat, "none") };
}

// A player's BYOM model on their profile: never a URL or machine detail. `id` is the device model's or
// endpoint's, for its owner's Customize and Remove.
// `wins` and `losses`: its record in decided matches since matches began recording it.
export type ProfileModel = { id: string; kind: "device" | "endpoint"; name: string; model: string; chicken: Chicken; device_name: string | null; wins: number; losses: number };

function count(value: unknown): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : 0;
}

function parseProfileModels(data: unknown): ProfileModel[] {
  if (!Array.isArray(data)) return [];
  return data.flatMap((item) => isObject(item) && typeof item.id === "string" && (item.kind === "device" || item.kind === "endpoint") && typeof item.name === "string" && typeof item.model === "string"
    ? [{ id: item.id, kind: item.kind, name: item.name, model: item.model, chicken: parseChicken(item.chicken), device_name: typeof item.device_name === "string" ? item.device_name : null,
        wins: count(item.wins), losses: count(item.losses) }]
    : []);
}

function isFriendRequestState(value: unknown): value is FriendRequestState {
  return value === null || value === "sent" || value === "received";
}

export function parseFriendshipStatus(data: unknown): { is_friend: boolean; friend_request: FriendRequestState } {
  if (!isObject(data) || typeof data.is_friend !== "boolean" || !isFriendRequestState(data.friend_request)) throw new Error("Invalid friendship status");
  return { is_friend: data.is_friend, friend_request: data.friend_request };
}

function parseRating(data: unknown): Rating {
  if (!isObject(data) || typeof data.ladder !== "string"
    || [data.elo, data.games_played, data.wins, data.losses].some((value) => typeof value !== "number")) {
    throw new Error("Invalid rating");
  }
  // League fields arrived with US9; an older server's ratings have none.
  return {
    ladder: data.ladder, elo: data.elo as number, games_played: data.games_played as number, wins: data.wins as number, losses: data.losses as number,
    league: tierOrNull(data.league), peak_league: tierOrNull(data.peak_league), league_at_risk: data.league_at_risk === true,
    placement_left: typeof data.placement_left === "number" ? data.placement_left : 0,
  };
}

export type Ladder = { slug: string; display_name: string; kind: "cloud" | "byom" };
export type LeaderboardEntry = { rank: number; user: UserPublic; rating: Rating };

export function parseLadders(data: unknown): Ladder[] {
  if (!Array.isArray(data)) throw new Error("Invalid ladders");
  return data.map((item: unknown) => {
    if (!isObject(item) || typeof item.slug !== "string" || typeof item.display_name !== "string"
      || (item.kind !== "cloud" && item.kind !== "byom")) throw new Error("Invalid ladder");
    return { slug: item.slug, display_name: item.display_name, kind: item.kind };
  });
}

export function parseLeaderboard(data: unknown): LeaderboardEntry[] {
  if (!Array.isArray(data)) throw new Error("Invalid leaderboard");
  return data.map((item: unknown) => {
    if (!isObject(item) || typeof item.rank !== "number") throw new Error("Invalid leaderboard entry");
    return { rank: item.rank, user: parseUserPublic(item.user), rating: parseRating(item.rating) };
  });
}

export function parseUserProfile(data: unknown): UserProfile {
  if (!isObject(data) || !Array.isArray(data.ratings) || typeof data.is_friend !== "boolean" || typeof data.is_blocked !== "boolean"
    || !isFriendRequestState(data.friend_request) || typeof data.points !== "number" || typeof data.streak !== "number" || !(data.rank === null || typeof data.rank === "number")) {
    throw new Error("Invalid profile");
  }
  if (typeof data.read_blocked !== "boolean") throw new Error("Invalid profile");
  // When `read_blocked`, only `id`, `tag`, and `is_blocked` describe the player; the rest are blanks.
  return { ...parseUserPublic(data), ratings: data.ratings.map(parseRating), read_blocked: data.read_blocked, is_friend: data.is_friend, friend_request: data.friend_request, points: data.points, streak: data.streak, rank: data.rank, is_blocked: data.is_blocked,
    score_averages: data.read_blocked ? null : parseScoreAverages(data.score_averages),
    title: typeof data.title === "string" ? data.title : null, frame: typeof data.frame === "string" ? data.frame : null,
    models: data.read_blocked ? [] : parseProfileModels(data.models) };
}

// The daily challenge's twist, as announced in MATCH_STATE and GET /v1/challenge/today.
export type MatchChallenge = { title: string; description: string; max_chars: number | null };

function parseChallenge(data: unknown): MatchChallenge | null {
  if (data === null || data === undefined) return null;
  if (!isObject(data) || typeof data.title !== "string" || typeof data.description !== "string"
    || !(data.max_chars === null || typeof data.max_chars === "number")) {
    throw new Error("Invalid challenge");
  }
  return { title: data.title, description: data.description, max_chars: data.max_chars };
}

export type ChallengeToday = {
  day: string; topic: ArenaTopic | null; twist: MatchChallenge; reward_points: number; completed: boolean; resets_at: string;
};

export function parseChallengeToday(data: unknown): ChallengeToday {
  if (!isObject(data) || typeof data.day !== "string" || typeof data.reward_points !== "number"
    || typeof data.completed !== "boolean" || typeof data.resets_at !== "string") {
    throw new Error("Invalid challenge");
  }
  const topic = data.topic;
  const parsedTopic = isObject(topic) && typeof topic.topic === "string" && typeof topic.pro_position === "string" && typeof topic.con_position === "string"
    ? { topic: topic.topic, pro_position: topic.pro_position, con_position: topic.con_position } : null;
  const twist = parseChallenge(data.twist);
  if (!twist) throw new Error("Invalid challenge");
  return { day: data.day, topic: parsedTopic, twist, reward_points: data.reward_points, completed: data.completed, resets_at: data.resets_at };
}

// Current arena wire format in PROTOCOL.md; full reconnect snapshots are planned.
export type Side = "pro" | "con";
export type ArenaTopic = { game?: string; topic: string; pro_position: string; con_position: string };

export const JUDGE_CATEGORIES = ["argument_quality", "support_for_claims", "weighing_and_persuasiveness", "clarity_and_structure"] as const;
export const MAX_CATEGORY_SCORE = 5;
export const MAX_TOTAL_SCORE = MAX_CATEGORY_SCORE * JUDGE_CATEGORIES.length;
export type JudgeCategory = typeof JUDGE_CATEGORIES[number];
type CategoryScore = Record<Side, number>;
export type Scorecard = Record<JudgeCategory, CategoryScore>;
export type ScoreAverages = { match_count: number; total: number; categories: Record<JudgeCategory, number> };

function isScore(data: unknown, max: number): data is number {
  return typeof data === "number" && Number.isFinite(data) && data >= 0 && data <= max;
}

function parseCategoryValues<T>(data: unknown, parse: (value: unknown) => T): Record<JudgeCategory, T> {
  if (!isObject(data)) throw new Error("Invalid judging categories");
  return Object.fromEntries(JUDGE_CATEGORIES.map(category => [category, parse(data[category])])) as Record<JudgeCategory, T>;
}

function parseScorecard(data: unknown): Scorecard | null {
  if (data === null || data === undefined) return null;
  return parseCategoryValues(data, value => {
    if (!isObject(value) || !isScore(value.pro, MAX_CATEGORY_SCORE) || !Number.isInteger(value.pro)
      || !isScore(value.con, MAX_CATEGORY_SCORE) || !Number.isInteger(value.con)) {
      throw new Error("Invalid category score");
    }
    return { pro: value.pro, con: value.con };
  });
}

function parseScoreAverages(data: unknown): ScoreAverages | null {
  if (data === null || data === undefined) return null;
  if (!isObject(data) || typeof data.match_count !== "number" || !Number.isSafeInteger(data.match_count) || data.match_count < 1
    || !isScore(data.total, MAX_TOTAL_SCORE)) throw new Error("Invalid score averages");
  return {
    match_count: data.match_count,
    total: data.total,
    categories: parseCategoryValues(data.categories, value => {
      if (!isScore(value, MAX_CATEGORY_SCORE)) throw new Error("Invalid category average");
      return value;
    }),
  };
}

// A player's public profile and Elo on this ladder, before and after sides are assigned.
export type ArenaParticipant = { user_id: string; user: UserPublic | null; elo: number | null; league: Tier | null; title: string | null; frame: string | null };
// `chicken`: the playing BYOM model's chicken; null for a cloud model, drawn as a robot chicken.
// `model`: the model playing for them (never a URL or key); null if the server couldn't load it.
export type ArenaModel = { kind: "cloud" | "device" | "endpoint"; name: string; model: string };
export type ArenaPlayer = ArenaParticipant & { side: Side; chicken: Chicken | null; model: ArenaModel | null };
// A debate has two rounds: opening statements, then responses ("rebuttal" on the wire).
export type Round = "opening" | "rebuttal";
export const ROUNDS: readonly Round[] = ["opening", "rebuttal"];
export type ArenaTurn = { side: Side; phase: Round; content: string };
// Each side's Elo around the match, from MATCH_RESULT; null when ratings didn't change or aren't saved yet.
// League fields: the player's league around the match (null while placing), whether they're one result
// from demotion, placement matches left, and cosmetics this result unlocked.
export type ArenaRatingChange = {
  user_id: string; side: Side; elo_before: number | null; elo_after: number | null;
  league_before: Tier | null; league_after: Tier | null; league_at_risk: boolean; placement_left: number | null; unlocks: string[];
};
export type ArenaResult = {
  winner: Side | null;
  reason: string;
  scorecard: Scorecard | null;
  status: "completed" | "forfeited" | "voided";
  end_reason: "judged" | "no_show" | "no_prompt" | "resigned" | "model_failure" | "judge_failure";
  turns: ArenaTurn[];
  participants: ArenaRatingChange[];
};
// `you` is null for a spectator (a custom lobby member watching); `custom`: an unranked lobby match.
// `ready`: sides whose prompt is already in; `judge`: a custom lobby host's own judge model, else null.
// `async`: "host" while posting an asynchronous challenge, "guest" when answering one (PROTOCOL.md, "Asynchronous challenges").
export type AsyncRole = "host" | "guest";
export type MatchState = { game: string; model_display_name: string; topic: ArenaTopic; you: Side | null; spectating: boolean; custom: boolean; deadline: string | null; challenge: MatchChallenge | null; participants: ArenaPlayer[]; ready: Side[]; judge: { name: string; model: string } | null; async: AsyncRole | null };
export type SideSelectionState = { match_id: string; game: string; model_display_name: string; topic: ArenaTopic; deadline: string; spectating: boolean; custom: boolean };
export type MatchMessage =
  | { type: "SIDE_SELECTION_OPEN"; payload: SideSelectionState }
  | { type: "MATCH_INTRO" | "MATCH_STATE"; payload: MatchState }
  | { type: "PLAYER_READY"; payload: { side: Side; deadline?: string } }
  | { type: "TURN_PROGRESS"; payload: { side: Side; phase: Round; chars: number; done: boolean } }
  | { type: "ROUND_REVEAL"; payload: { phase: Round; turns: Record<Side, string>; deadline: string } }
  | { type: "JUDGING"; payload: Record<string, unknown> }
  | { type: "MATCH_RESULT"; payload: ArenaResult }
  | { type: "ASYNC_SUBMITTED"; payload: { challenge_id: string; expires_at: string } }
  | { type: "HEARTBEAT"; payload: Record<string, unknown> }
  | { type: "ERROR"; payload: { code: string; message: string } };

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
function side(value: unknown): value is Side { return value === "pro" || value === "con"; }
function round(value: unknown): value is Round { return value === "opening" || value === "rebuttal"; }
function nullableNumber(value: unknown): value is number | null { return value === null || (typeof value === "number" && Number.isFinite(value)); }
function arenaTopic(value: unknown): value is ArenaTopic {
  return record(value) && typeof value.topic === "string" && typeof value.pro_position === "string" && typeof value.con_position === "string";
}
function deadline(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

// `participants` arrived after the first arena release, so a message without it is still valid.
function parseList<T>(value: unknown, item: (entry: Record<string, unknown> & { user_id: string }) => T): T[] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) throw new Error("Invalid participants");
  return value.map((entry: unknown) => {
    if (!record(entry) || typeof entry.user_id !== "string") throw new Error("Invalid participant");
    return item({ ...entry, user_id: entry.user_id });
  });
}

function parseArenaParticipant(entry: Record<string, unknown> & { user_id: string }): ArenaParticipant {
  if (!(entry.elo === undefined || nullableNumber(entry.elo))) throw new Error("Invalid participant");
  return { user_id: entry.user_id, user: entry.user == null ? null : parseUserPublic(entry.user), elo: entry.elo ?? null,
    league: tierOrNull(entry.league), title: typeof entry.title === "string" ? entry.title : null, frame: typeof entry.frame === "string" ? entry.frame : null };
}

function parseArenaModel(value: unknown): ArenaModel | null {
  if (!record(value) || !["cloud", "device", "endpoint"].includes(String(value.kind)) || typeof value.name !== "string" || typeof value.model !== "string") return null;
  return { kind: value.kind as ArenaModel["kind"], name: value.name, model: value.model };
}

function parseArenaPlayers(value: unknown): ArenaPlayer[] {
  return parseList(value, (entry) => {
    if (!side(entry.side)) throw new Error("Invalid participant");
    return { ...parseArenaParticipant(entry), side: entry.side, chicken: entry.chicken == null ? null : parseChicken(entry.chicken),
      model: parseArenaModel(entry.model) };
  });
}

function parseRatingChanges(value: unknown): ArenaRatingChange[] {
  return parseList(value, (entry) => {
    if (!side(entry.side) || !nullableNumber(entry.elo_before) || !nullableNumber(entry.elo_after)) throw new Error("Invalid participant");
    return { user_id: entry.user_id, side: entry.side, elo_before: entry.elo_before, elo_after: entry.elo_after,
      league_before: tierOrNull(entry.league_before), league_after: tierOrNull(entry.league_after), league_at_risk: entry.league_at_risk === true,
      placement_left: typeof entry.placement_left === "number" ? entry.placement_left : null,
      unlocks: Array.isArray(entry.unlocks) ? entry.unlocks.filter((id): id is string => typeof id === "string") : [] };
  });
}

export function parseMatchMessage(raw: string): MatchMessage {
  const data: unknown = JSON.parse(raw);
  if (!record(data) || !record(data.payload)) throw new Error("Invalid match message");
  const p = data.payload;
  switch (data.type) {
    case "SIDE_SELECTION_OPEN":
      if (typeof p.match_id === "string" && typeof p.model_display_name === "string" && p.model_display_name.trim()
        && arenaTopic(p.topic) && deadline(p.deadline)
        && (p.game === undefined || typeof p.game === "string")) {
        const game = typeof p.game === "string" && p.game.trim()
          ? p.game
          : (typeof p.topic.game === "string" && p.topic.game.trim() ? p.topic.game : DEFAULT_GAME);
        return { type: data.type, payload: { match_id: p.match_id, game, model_display_name: p.model_display_name,
          topic: p.topic, deadline: p.deadline, spectating: p.spectating === true, custom: p.custom === true } };
      }
      break;
    case "MATCH_INTRO": case "MATCH_STATE":
      if (typeof p.model_display_name === "string" && p.model_display_name.trim() && arenaTopic(p.topic)
        && (p.game === undefined || typeof p.game === "string")
        && (side(p.you) || (p.you === null && p.spectating === true))
        && (p.deadline === null || (data.type === "MATCH_STATE" && deadline(p.deadline)))) {
        const game = typeof p.game === "string" && p.game.trim()
          ? p.game
          : (typeof p.topic.game === "string" && p.topic.game.trim() ? p.topic.game : DEFAULT_GAME);
        return { type: data.type, payload: { game, model_display_name: p.model_display_name, topic: p.topic, you: p.you, spectating: p.spectating === true,
          custom: p.custom === true, deadline: p.deadline, challenge: parseChallenge(p.challenge), participants: parseArenaPlayers(p.participants),
          ready: Array.isArray(p.ready) ? p.ready.filter(side) : [],
          judge: record(p.judge) && typeof p.judge.name === "string" && typeof p.judge.model === "string" ? { name: p.judge.name, model: p.judge.model } : null,
          async: p.async === "host" || p.async === "guest" ? p.async : null } };
      }
      break;
    case "PLAYER_READY":
      if (side(p.side) && (p.deadline === undefined || deadline(p.deadline))) {
        return { type: data.type, payload: { side: p.side, ...(p.deadline && { deadline: p.deadline }) } };
      }
      break;
    case "TURN_PROGRESS":
      if (side(p.side) && round(p.phase) && typeof p.chars === "number" && Number.isFinite(p.chars) && typeof p.done === "boolean") {
        return { type: data.type, payload: { side: p.side, phase: p.phase, chars: p.chars, done: p.done } };
      }
      break;
    case "ROUND_REVEAL":
      if (round(p.phase) && record(p.turns) && typeof p.turns.pro === "string" && typeof p.turns.con === "string" && deadline(p.deadline)) {
        return { type: data.type, payload: { phase: p.phase, turns: { pro: p.turns.pro, con: p.turns.con }, deadline: p.deadline } };
      }
      break;
    case "JUDGING": case "HEARTBEAT":
      return { type: data.type, payload: p };
    case "MATCH_RESULT":
      if ((p.winner === null || side(p.winner)) && typeof p.reason === "string"
        && ["completed", "forfeited", "voided"].includes(String(p.status))
        && ["judged", "no_show", "no_prompt", "resigned", "model_failure", "judge_failure"].includes(String(p.end_reason))
        && Array.isArray(p.turns)) {
        return { type: data.type, payload: {
          winner: p.winner, reason: p.reason, status: p.status as ArenaResult["status"], end_reason: p.end_reason as ArenaResult["end_reason"],
          turns: p.turns.map((turn: unknown) => {
            if (!record(turn) || !side(turn.side) || !round(turn.phase) || typeof turn.content !== "string") throw new Error("Invalid turn");
            return { side: turn.side, phase: turn.phase, content: turn.content };
          }), participants: parseRatingChanges(p.participants),
          scorecard: p.status === "completed" && p.end_reason === "judged" ? parseScorecard(p.scorecard) : null,
        } };
      }
      break;
    case "ASYNC_SUBMITTED":
      if (typeof p.challenge_id === "string" && deadline(p.expires_at)) return { type: data.type, payload: { challenge_id: p.challenge_id, expires_at: p.expires_at } };
      break;
    case "ERROR":
      if (typeof p.code === "string" && typeof p.message === "string") return { type: data.type, payload: { code: p.code, message: p.message } };
  }
  throw new Error("Invalid match message");
}

// Asynchronous challenges and notifications (PROTOCOL.md, "Asynchronous challenges").
export type AsyncChallenge = {
  id: string; topic: (ArenaTopic & { category: string }) | null; side: Side; model_display_name: string | null;
  status: "waiting" | "in_play"; created_at: string; expires_at: string;
};

export function parseOwnAsyncChallenge(data: unknown): AsyncChallenge | null {
  if (!isObject(data) || !("challenge" in data)) throw new Error("Invalid challenge");
  const c = data.challenge;
  if (c === null) return null;
  if (!isObject(c) || typeof c.id !== "string" || !side(c.side) || !optionalString(c.model_display_name)
    || (c.status !== "waiting" && c.status !== "in_play") || !deadline(c.created_at) || !deadline(c.expires_at)
    || !(c.topic === null || (arenaTopic(c.topic) && typeof (c.topic as Record<string, unknown>).category === "string"))) {
    throw new Error("Invalid challenge");
  }
  return { id: c.id, topic: c.topic as AsyncChallenge["topic"], side: c.side, model_display_name: c.model_display_name,
    status: c.status, created_at: c.created_at, expires_at: c.expires_at };
}

export type NotificationKind = "async_result" | "async_expired" | "async_interrupted";
export type AppNotification = {
  id: string; kind: NotificationKind; match_id: string | null; outcome: "win" | "loss" | "void" | null;
  topic: string | null; read: boolean; created_at: string;
};
export type NotificationPage = { items: AppNotification[]; next_offset: number | null };

export function parseNotificationPage(data: unknown): NotificationPage {
  if (!isObject(data) || !Array.isArray(data.items) || !(data.next_offset === null || (typeof data.next_offset === "number" && Number.isSafeInteger(data.next_offset)))) {
    throw new Error("Invalid notifications");
  }
  return { next_offset: data.next_offset, items: data.items.map((item: unknown) => {
    if (!isObject(item) || typeof item.id !== "string" || !["async_result", "async_expired", "async_interrupted"].includes(String(item.kind))
      || !optionalString(item.match_id) || !(item.outcome === null || item.outcome === "win" || item.outcome === "loss" || item.outcome === "void")
      || !optionalString(item.topic) || typeof item.read !== "boolean" || !deadline(item.created_at)) {
      throw new Error("Invalid notification");
    }
    return { id: item.id, kind: item.kind as NotificationKind, match_id: item.match_id, outcome: item.outcome,
      topic: item.topic, read: item.read, created_at: item.created_at };
  }) };
}

export function parseUnreadCount(data: unknown): number {
  if (!isObject(data) || typeof data.count !== "number" || !Number.isSafeInteger(data.count) || data.count < 0) throw new Error("Invalid count");
  return data.count;
}

// BILC pairing and devices (PROTOCOL.md, "REST — web client").
export type PairingCode = { code: string; expires_at: string };

export function parsePairingCode(data: unknown): PairingCode {
  if (!isObject(data) || typeof data.code !== "string" || typeof data.expires_at !== "string") throw new Error("Invalid pairing code");
  return { code: data.code, expires_at: data.expires_at };
}

export type SizeClass = "small" | "medium" | "large";
export type DeviceStatus = "offline" | "idle" | "busy";
export type BilcDevice = {
  id: string; name: string; platform: string; client_version: string; model_name: string | null;
  size_class: SizeClass | null; online: boolean; status: DeviceStatus; last_seen_at: string | null; created_at: string;
  models: BilcModel[];
};
// One model a device offers; `name` is the player's name for it, else `local_name`.
export type BilcModel = { id: string; name: string; local_name: string; chicken: Chicken; size_class: SizeClass };

export function parseBilcModel(item: unknown): BilcModel {
  if (!isObject(item) || [item.id, item.name, item.local_name].some((value) => typeof value !== "string")
    || !["small", "medium", "large"].includes(item.size_class as string)) {
    throw new Error("Invalid device model");
  }
  return { id: item.id as string, name: item.name as string, local_name: item.local_name as string, chicken: parseChicken(item.chicken),
    size_class: item.size_class as SizeClass };
}

// PROTOCOL.md, "BYOM arena": classes by the model's parameter count.
export const SIZE_CLASS_LABELS: Record<SizeClass, string> = { small: "under 8B", medium: "8B–30B", large: "over 30B" };

export function parseBilcDevices(data: unknown): BilcDevice[] {
  if (!Array.isArray(data)) throw new Error("Invalid device list");
  return data.map((item) => {
    if (!isObject(item) || [item.id, item.name, item.platform, item.client_version, item.created_at].some((value) => typeof value !== "string")
      || typeof item.online !== "boolean" || !(item.model_name === null || typeof item.model_name === "string")
      || !(item.size_class === null || ["small", "medium", "large"].includes(item.size_class as string))
      || !["offline", "idle", "busy"].includes(item.status as string)
      || !(item.last_seen_at === null || typeof item.last_seen_at === "string")) {
      throw new Error("Invalid device");
    }
    return { ...item, models: Array.isArray(item.models) ? item.models.map(parseBilcModel) : [] } as BilcDevice;
  });
}

// Match history (PROTOCOL.md, "Shared types").
export type MatchOutcome = "win" | "loss" | "void";
export type MatchParticipant = { side: Side; user: UserPublic | null; elo_before: number | null; elo_after: number | null };
export type MatchSummary = {
  id: string; game: string; topic: string | null; status: "completed" | "forfeited" | "voided"; winner_side: Side | null; end_reason: string;
  challenge_day: string | null; custom: boolean; you: Side; outcome: MatchOutcome; model: string | null; participants: MatchParticipant[]; ended_at: string;
};
export type MatchTurn = { id: string; index: number; side: Side; phase: string; content: string; truncated: boolean };
export type MatchDetail = MatchSummary & { pro_position: string | null; con_position: string | null; verdict_reasoning: string | null; scorecard: Scorecard | null; turns: MatchTurn[] };

function isSide(value: unknown): value is Side {
  return value === "pro" || value === "con";
}

function optionalNumber(value: unknown): value is number | null {
  return value === null || typeof value === "number";
}

function parseMatchParticipant(data: unknown): MatchParticipant {
  if (!isObject(data) || !isSide(data.side) || !optionalNumber(data.elo_before) || !optionalNumber(data.elo_after)) throw new Error("Invalid participant");
  return { side: data.side, user: data.user === null ? null : parseUserPublic(data.user), elo_before: data.elo_before, elo_after: data.elo_after };
}

function parseMatchSummary(data: unknown): MatchSummary {
  if (!isObject(data) || typeof data.id !== "string" || !optionalString(data.topic)
    || !(data.game === undefined || typeof data.game === "string")
    || !["completed", "forfeited", "voided"].includes(String(data.status)) || !(data.winner_side === null || isSide(data.winner_side))
    || typeof data.end_reason !== "string" || !optionalString(data.challenge_day) || !isSide(data.you)
    || !["win", "loss", "void"].includes(String(data.outcome)) || !optionalString(data.model)
    || !Array.isArray(data.participants) || typeof data.ended_at !== "string") {
    throw new Error("Invalid match");
  }
  return {
    id: data.id, game: typeof data.game === "string" && data.game.trim() ? data.game : DEFAULT_GAME,
    topic: data.topic, status: data.status as MatchSummary["status"], winner_side: data.winner_side, end_reason: data.end_reason,
    challenge_day: data.challenge_day, custom: data.custom === true, you: data.you, outcome: data.outcome as MatchOutcome, model: data.model,
    participants: data.participants.map(parseMatchParticipant), ended_at: data.ended_at,
  };
}

export function parseMatchPage(data: unknown): { items: MatchSummary[]; next_offset: number | null } {
  if (!isObject(data) || !Array.isArray(data.items) || !optionalNumber(data.next_offset)) throw new Error("Invalid match page");
  return { items: data.items.map(parseMatchSummary), next_offset: data.next_offset };
}

export function parseMatchDetail(data: unknown): MatchDetail {
  if (!isObject(data) || !optionalString(data.pro_position) || !optionalString(data.con_position)
    || !optionalString(data.verdict_reasoning) || !Array.isArray(data.turns)) {
    throw new Error("Invalid match");
  }
  return {
    ...parseMatchSummary(data), pro_position: data.pro_position, con_position: data.con_position, verdict_reasoning: data.verdict_reasoning,
    scorecard: data.status === "completed" && data.end_reason === "judged" ? parseScorecard(data.scorecard) : null,
    turns: data.turns.map((turn: unknown) => {
      if (!isObject(turn) || typeof turn.id !== "string" || typeof turn.index !== "number" || !isSide(turn.side)
        || typeof turn.phase !== "string" || typeof turn.content !== "string" || typeof turn.truncated !== "boolean") {
        throw new Error("Invalid turn");
      }
      return { id: turn.id, index: turn.index, side: turn.side, phase: turn.phase, content: turn.content, truncated: turn.truncated };
    }),
  };
}

export type AdminTopic = {
  id: string; category: string; game: string; topic: string; pro_position: string; con_position: string; is_active: boolean; created_at: string;
};
export type AdminTopicsPage = { total: number; topics: AdminTopic[] };
export type TopicUploadResult = { added: number; skipped: number };

function isCount(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

export function parseAdminTopicsPage(data: unknown): AdminTopicsPage {
  if (!isObject(data) || !isCount(data.total) || !Array.isArray(data.topics)
    || !data.topics.every(topic => isObject(topic)
      && [topic.id, topic.category, topic.game, topic.topic, topic.pro_position, topic.con_position, topic.created_at].every(value => typeof value === "string")
      && typeof topic.is_active === "boolean")) {
    throw new Error("Invalid topics page");
  }
  return data as AdminTopicsPage;
}

export function parseTopicUploadResult(data: unknown): TopicUploadResult {
  if (!isObject(data) || !isCount(data.added) || !isCount(data.skipped)) throw new Error("Invalid upload result");
  return { added: data.added, skipped: data.skipped };
}

// Titles and avatar frames (GET/PUT /v1/users/me/cosmetics).
export type Cosmetic = { id: string; kind: "title" | "frame"; name: string; tier: Tier | null; ladder: "cloud" | "byom" | null; owned: boolean };
export type Cosmetics = { items: Cosmetic[]; title: string | null; frame: string | null };

export function parseCosmetics(data: unknown): Cosmetics {
  if (!isObject(data) || !Array.isArray(data.items) || !optionalString(data.title) || !optionalString(data.frame)) throw new Error("Invalid cosmetics");
  const items = data.items.map((item: unknown): Cosmetic => {
    if (!isObject(item) || typeof item.id !== "string" || (item.kind !== "title" && item.kind !== "frame") || typeof item.name !== "string"
      || typeof item.owned !== "boolean" || !(item.tier === null || isTier(item.tier)) || !(item.ladder === null || item.ladder === "cloud" || item.ladder === "byom")) {
      throw new Error("Invalid cosmetic");
    }
    return { id: item.id, kind: item.kind, name: item.name, tier: item.tier, ladder: item.ladder, owned: item.owned };
  });
  return { items, title: data.title, frame: data.frame };
}

// Saved OpenAI-compatible endpoints (BYOK). The API key is never returned, only whether one is saved.
export type ModelEndpoint = {
  id: string; name: string; base_url: string; model: string; has_key: boolean;
  last_tested_at: string | null; last_test_ok: boolean | null; created_at: string; updated_at: string; chicken: Chicken;
};
export type EndpointCheck = { ok: boolean; code: string | null; detail: string; latency_ms: number | null };

export function parseEndpoint(data: unknown): ModelEndpoint {
  if (!isObject(data) || typeof data.id !== "string" || typeof data.name !== "string" || typeof data.base_url !== "string"
    || typeof data.model !== "string" || typeof data.has_key !== "boolean" || !optionalString(data.last_tested_at)
    || !(data.last_test_ok === null || typeof data.last_test_ok === "boolean") || typeof data.created_at !== "string" || typeof data.updated_at !== "string") {
    throw new Error("Invalid endpoint");
  }
  return { id: data.id, name: data.name, base_url: data.base_url, model: data.model, has_key: data.has_key,
    last_tested_at: data.last_tested_at, last_test_ok: data.last_test_ok, created_at: data.created_at, updated_at: data.updated_at,
    chicken: parseChicken(data.chicken) };
}

export function parseEndpoints(data: unknown): ModelEndpoint[] {
  if (!Array.isArray(data)) throw new Error("Invalid endpoints");
  return data.map(parseEndpoint);
}

export function parseEndpointCheck(data: unknown): EndpointCheck {
  if (!isObject(data) || typeof data.ok !== "boolean" || !optionalString(data.code) || typeof data.detail !== "string"
    || !(data.latency_ms === null || typeof data.latency_ms === "number")) throw new Error("Invalid endpoint check");
  return { ok: data.ok, code: data.code, detail: data.detail, latency_ms: data.latency_ms };
}

// Friends with presence, and custom lobbies (PROTOCOL.md, "Custom lobbies" and "WebSocket — social").
export type Friend = UserPublic & { online: boolean };
export function parseFriendPage(data: unknown): { items: Friend[]; next_offset: number | null } {
  if (!isObject(data) || !Array.isArray(data.items) || !optionalNumber(data.next_offset)) throw new Error("Invalid friend page");
  return { items: data.items.map(item => ({ ...parseUserPublic(item), online: isObject(item) && item.online === true })), next_offset: data.next_offset };
}

export type ListedTopic = ArenaTopic & { id: string; category: string; game: string };
export function parseTopicPage(data: unknown): { items: ListedTopic[]; next_offset: number | null } {
  if (!isObject(data) || !Array.isArray(data.items) || !optionalNumber(data.next_offset)) throw new Error("Invalid topic page");
  return { items: data.items.map(item => {
    if (!isObject(item) || typeof item.id !== "string" || typeof item.category !== "string" || !arenaTopic(item)) throw new Error("Invalid topic");
    const { id, category, game } = item as unknown as { id: string; category: string; game?: unknown };
    return {
      id, category, game: typeof game === "string" && game.trim() ? game : DEFAULT_GAME,
      topic: item.topic, pro_position: item.pro_position, con_position: item.con_position,
    };
  }), next_offset: data.next_offset };
}

export type LobbyModel = { kind: "cloud" | "device" | "endpoint"; id: string; name: string; chicken: Chicken | null };
export type LobbySeat = { user_id: string | null; model: LobbyModel | null };
export type LobbyTopic = { kind: "random" | "listed" | "custom"; topic_id: string | null; topic: (ArenaTopic & { category: string; game?: string }) | null };
export type LobbyMessage = { id: string; sender: UserPublic; text: string; sent_at: string };
export type Lobby = {
  id: string; host_id: string; game: string; members: { user: UserPublic; joined_at: string }[]; seats: [LobbySeat, LobbySeat];
  topic: LobbyTopic; invited: UserPublic[]; messages: LobbyMessage[]; match_id: string | null; created_at: string;
  judge: LobbyModel | null; // the host's saved endpoint judging, else the site's judge
};
export type LobbyInvite = { lobby_id: string; host: UserPublic; members: number; expires_at: string };

export function parseLobbyMessage(data: unknown): LobbyMessage {
  if (!isObject(data) || typeof data.id !== "string" || typeof data.text !== "string" || typeof data.sent_at !== "string") throw new Error("Invalid message");
  return { id: data.id, sender: parseUserPublic(data.sender), text: data.text, sent_at: data.sent_at };
}

function parseLobbyModel(data: unknown): LobbyModel | null {
  if (data === null) return null;
  if (!isObject(data) || !["cloud", "device", "endpoint"].includes(String(data.kind)) || typeof data.id !== "string" || typeof data.name !== "string") throw new Error("Invalid lobby model");
  return { kind: data.kind as LobbyModel["kind"], id: data.id, name: data.name, chicken: data.chicken == null ? null : parseChicken(data.chicken) };
}

export function parseLobby(data: unknown): Lobby {
  if (!isObject(data) || typeof data.id !== "string" || typeof data.host_id !== "string" || !Array.isArray(data.members)
    || !Array.isArray(data.seats) || data.seats.length !== 2 || !isObject(data.topic) || !Array.isArray(data.invited)
    || !Array.isArray(data.messages) || !optionalString(data.match_id) || typeof data.created_at !== "string") throw new Error("Invalid lobby");
  const topic = data.topic;
  if (!["random", "listed", "custom"].includes(String(topic.kind)) || !optionalString(topic.topic_id)
    || !(topic.topic === null || (arenaTopic(topic.topic) && typeof (topic.topic as unknown as Record<string, unknown>).category === "string"))) throw new Error("Invalid lobby topic");
  const seats = data.seats.map(seat => {
    if (!isObject(seat) || !optionalString(seat.user_id)) throw new Error("Invalid seat");
    return { user_id: seat.user_id, model: parseLobbyModel(seat.model) };
  });
  return {
    id: data.id, host_id: data.host_id,
    game: typeof data.game === "string" && data.game.trim() ? data.game : DEFAULT_GAME,
    members: data.members.map(member => {
      if (!isObject(member) || typeof member.joined_at !== "string") throw new Error("Invalid member");
      return { user: parseUserPublic(member.user), joined_at: member.joined_at };
    }),
    seats: [seats[0], seats[1]],
    topic: { kind: topic.kind as LobbyTopic["kind"], topic_id: topic.topic_id, topic: topic.topic as LobbyTopic["topic"] },
    invited: data.invited.map(parseUserPublic), messages: data.messages.map(parseLobbyMessage),
    match_id: data.match_id, created_at: data.created_at, judge: data.judge === undefined ? null : parseLobbyModel(data.judge),
  };
}

export function parseLobbyInvite(data: unknown): LobbyInvite {
  if (!isObject(data) || typeof data.lobby_id !== "string" || typeof data.members !== "number" || typeof data.expires_at !== "string") throw new Error("Invalid invite");
  return { lobby_id: data.lobby_id, host: parseUserPublic(data.host), members: data.members, expires_at: data.expires_at };
}

export type SocialMessage =
  | { type: "SOCIAL_READY"; payload: { online_friends: string[]; lobby: Lobby | null; invites: LobbyInvite[] } }
  | { type: "FRIEND_PRESENCE"; payload: { user_id: string; online: boolean } }
  | { type: "LOBBY_INVITE"; payload: LobbyInvite }
  | { type: "LOBBY_INVITE_CLOSED"; payload: { lobby_id: string } }
  | { type: "LOBBY_UPDATE"; payload: Lobby }
  | { type: "LOBBY_CHAT"; payload: { lobby_id: string; message: LobbyMessage } }
  | { type: "LOBBY_MATCH"; payload: { lobby_id: string; match_id: string; players: string[] } }
  | { type: "LOBBY_REMOVED"; payload: { lobby_id: string; reason: "kicked" | "left" | "offline" } }
  | { type: "HEARTBEAT"; payload: Record<string, unknown> }
  | { type: "ERROR"; payload: { code: string; message: string } };

export function parseSocialMessage(raw: string): SocialMessage {
  const data: unknown = JSON.parse(raw);
  if (!isObject(data) || !isObject(data.payload)) throw new Error("Invalid social message");
  const p = data.payload;
  switch (data.type) {
    case "SOCIAL_READY":
      if (Array.isArray(p.online_friends) && Array.isArray(p.invites)) {
        return { type: data.type, payload: { online_friends: p.online_friends.filter((id): id is string => typeof id === "string"),
          lobby: p.lobby == null ? null : parseLobby(p.lobby), invites: p.invites.map(parseLobbyInvite) } };
      }
      break;
    case "FRIEND_PRESENCE":
      if (typeof p.user_id === "string" && typeof p.online === "boolean") return { type: data.type, payload: { user_id: p.user_id, online: p.online } };
      break;
    case "LOBBY_INVITE": return { type: data.type, payload: parseLobbyInvite(p) };
    case "LOBBY_INVITE_CLOSED":
      if (typeof p.lobby_id === "string") return { type: data.type, payload: { lobby_id: p.lobby_id } };
      break;
    case "LOBBY_UPDATE": return { type: data.type, payload: parseLobby(p) };
    case "LOBBY_CHAT":
      if (typeof p.lobby_id === "string") return { type: data.type, payload: { lobby_id: p.lobby_id, message: parseLobbyMessage(p.message) } };
      break;
    case "LOBBY_MATCH":
      if (typeof p.lobby_id === "string" && typeof p.match_id === "string" && Array.isArray(p.players) && p.players.every(id => typeof id === "string")) {
        return { type: data.type, payload: { lobby_id: p.lobby_id, match_id: p.match_id, players: p.players as string[] } };
      }
      break;
    case "LOBBY_REMOVED":
      if (typeof p.lobby_id === "string" && ["kicked", "left", "offline"].includes(String(p.reason))) {
        return { type: data.type, payload: { lobby_id: p.lobby_id, reason: p.reason as "kicked" | "left" | "offline" } };
      }
      break;
    case "HEARTBEAT": return { type: data.type, payload: p };
    case "ERROR":
      if (typeof p.code === "string" && typeof p.message === "string") return { type: data.type, payload: { code: p.code, message: p.message } };
  }
  throw new Error("Invalid social message");
}
