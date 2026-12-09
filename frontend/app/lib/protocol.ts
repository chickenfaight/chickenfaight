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

export type Arena = { id: string; display_name: string; kind: "provided" | "byom" };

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
      || (item.kind !== "provided" && item.kind !== "byom") || ids.has(item.id)) {
      throw new Error("Invalid arena");
    }
    ids.add(item.id);
    return { id: item.id, display_name: item.display_name, kind: item.kind };
  });
}

export type QueueStatus =
  | { status: "none" | "queued" }
  | { status: "matched"; match_id: string };

export function parseQueueStatus(data: unknown): QueueStatus {
  if (typeof data !== "object" || data === null || !("status" in data)) {
    throw new Error("Invalid queue status");
  }
  if (data.status === "none" || data.status === "queued") return { status: data.status };
  if (data.status === "matched" && "match_id" in data && typeof data.match_id === "string" && data.match_id.trim()) {
    return { status: "matched", match_id: data.match_id };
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

export type Rating = { ladder: string; elo: number; games_played: number; wins: number; losses: number };
// A pending friend request between the caller and a player: "sent" by the caller, or "received" from them.
export type FriendRequestState = "sent" | "received" | null;
export type UserProfile = UserPublic & { ratings: Rating[]; read_blocked: boolean; is_blocked: boolean; is_friend: boolean; friend_request: FriendRequestState; points: number; streak: number; rank: number | null };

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
  return data as Rating;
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
  return { ...parseUserPublic(data), ratings: data.ratings.map(parseRating), read_blocked: data.read_blocked, is_friend: data.is_friend, friend_request: data.friend_request, points: data.points, streak: data.streak, rank: data.rank, is_blocked: data.is_blocked };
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
export type ArenaResult = {
  winner: Side | null;
  reason: string;
  status: "completed" | "forfeited" | "voided";
  end_reason: "judged" | "no_show" | "no_prompt" | "resigned" | "model_failure" | "judge_failure";
  arguments: Record<Side, string>;
};
export type MatchMessage =
  | { type: "MATCH_STATE"; payload: { game: string; model_display_name: string; topic: ArenaTopic; you: Side; deadline: string | null; challenge: MatchChallenge | null } }
  | { type: "TURN_DELTA"; payload: { delta: string } }
  | { type: "TURN_END" | "JUDGING"; payload: Record<string, unknown> }
  | { type: "MATCH_RESULT"; payload: ArenaResult }
  | { type: "HEARTBEAT"; payload: Record<string, unknown> }
  | { type: "ERROR"; payload: { code: string; message: string } };

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
function side(value: unknown): value is Side { return value === "pro" || value === "con"; }

export function parseMatchMessage(raw: string): MatchMessage {
  const data: unknown = JSON.parse(raw);
  if (!record(data) || !record(data.payload)) throw new Error("Invalid match message");
  const p = data.payload;
  switch (data.type) {
    case "MATCH_STATE":
      if (typeof p.model_display_name === "string" && p.model_display_name.trim() && record(p.topic) && typeof p.topic.topic === "string" && typeof p.topic.pro_position === "string"
        && typeof p.topic.con_position === "string" && side(p.you)
        && (p.game === undefined || typeof p.game === "string")
        && (p.topic.game === undefined || typeof p.topic.game === "string")
        && (p.deadline === null || (typeof p.deadline === "string" && Number.isFinite(Date.parse(p.deadline))))) {
        const game = typeof p.game === "string" && p.game.trim()
          ? p.game
          : (typeof p.topic.game === "string" && p.topic.game.trim() ? p.topic.game : DEFAULT_GAME);
        return {
          type: data.type,
          payload: {
            game,
            model_display_name: p.model_display_name,
            topic: { ...(p.topic as ArenaTopic), game },
            you: p.you,
            deadline: p.deadline,
            challenge: parseChallenge(p.challenge),
          },
        };
      }
      break;
    case "TURN_DELTA":
      if (typeof p.delta === "string") return { type: data.type, payload: { delta: p.delta } };
      break;
    case "TURN_END": case "JUDGING": case "HEARTBEAT":
      return { type: data.type, payload: p };
    case "MATCH_RESULT":
      if ((p.winner === null || side(p.winner)) && typeof p.reason === "string"
        && ["completed", "forfeited", "voided"].includes(String(p.status))
        && ["judged", "no_show", "no_prompt", "resigned", "model_failure", "judge_failure"].includes(String(p.end_reason))
        && record(p.arguments) && typeof p.arguments.pro === "string" && typeof p.arguments.con === "string") {
        return { type: data.type, payload: p as ArenaResult };
      }
      break;
    case "ERROR":
      if (typeof p.code === "string" && typeof p.message === "string") return { type: data.type, payload: { code: p.code, message: p.message } };
  }
  throw new Error("Invalid match message");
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
};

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
    return item as BilcDevice;
  });
}

// Match history (PROTOCOL.md, "Shared types").
export type MatchOutcome = "win" | "loss" | "void";
export type MatchParticipant = { side: Side; user: UserPublic | null; elo_before: number | null; elo_after: number | null };
export type MatchSummary = {
  id: string; game: string; topic: string | null; status: "completed" | "forfeited" | "voided"; winner_side: Side | null; end_reason: string;
  challenge_day: string | null; you: Side; outcome: MatchOutcome; model: string | null; participants: MatchParticipant[]; ended_at: string;
};
export type MatchTurn = { id: string; index: number; side: Side; phase: string; content: string; truncated: boolean };
export type MatchDetail = MatchSummary & { pro_position: string | null; con_position: string | null; verdict_reasoning: string | null; turns: MatchTurn[] };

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
    challenge_day: data.challenge_day, you: data.you, outcome: data.outcome as MatchOutcome, model: data.model,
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
