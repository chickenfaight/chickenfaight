import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node executes the TypeScript source directly; Next disallows .ts imports.
import { formatSideLabel, getGameMeta, parseArenaStats, parseGames, parseMatchDetail, parseMatchMessage, parseQueueStatus, parseUserProfile } from "../../app/lib/protocol.ts";

const state = { type: "MATCH_STATE", payload: { model_display_name: "Test", topic: { category: "T", topic: "Topic", pro_position: "P", con_position: "C" }, you: "pro", deadline: "2026-11-15T12:00:00Z", challenge: null } };
const selection = { type: "SIDE_SELECTION_OPEN", payload: {
  match_id: "33333333-3333-4333-8333-333333333333", model_display_name: "Test", topic: state.payload.topic,
  deadline: "2026-11-15T11:58:00Z",
} };
const intro = { type: "MATCH_INTRO", payload: { ...state.payload, deadline: null } };
test("match parser accepts every implemented message", () => {
  for (const message of [state, intro, selection,
    { type: "TURN_PROGRESS", payload: { side: "pro", phase: "opening", chars: 42, done: false } },
    { type: "ROUND_REVEAL", payload: { phase: "rebuttal", turns: { pro: "<script>literal</script>", con: "C" }, deadline: "2026-11-15T12:00:15Z" } },
    ...["JUDGING", "HEARTBEAT"].map(type => ({ type, payload: {} })),
    { type: "ERROR", payload: { code: "BAD_MESSAGE", message: "Try again" } },
    ...["judged", "no_show", "no_prompt", "resigned", "model_failure", "judge_failure"].map(end_reason => ({ type: "MATCH_RESULT", payload: { winner: null, reason: "Done", status: "voided", end_reason, turns: [{ side: "pro", phase: "opening", content: "P" }] } }))]) {
    assert.equal(parseMatchMessage(JSON.stringify(message)).type, message.type);
  }
});
test("selection carries a deadline but exposes no players and the reveal starts no prompt timer", () => {
  const withPlayers = { ...selection, payload: { ...selection.payload, participants: [{ user_id: "u1" }] } };
  // A player's selection message: not a spectator, not a custom lobby's match.
  assert.deepEqual(parseMatchMessage(JSON.stringify(withPlayers)), { ...selection, payload: { ...selection.payload, game: "Debate", spectating: false, custom: false } });
  assert.throws(() => parseMatchMessage(JSON.stringify({ ...selection, payload: { ...selection.payload, deadline: null } })));
  assert.throws(() => parseMatchMessage(JSON.stringify({ ...intro, payload: state.payload })));
});
test("invalid match payloads fail closed", () => {
  for (const message of [null, [], {}, { type: "UNKNOWN", payload: {} },
    { ...state, payload: { ...state.payload, deadline: "yesterday" } },
    { ...state, payload: { ...state.payload, you: "other" } },
    { type: "TURN_PROGRESS", payload: { side: "pro", phase: "closing", chars: 1, done: false } },
    { type: "ROUND_REVEAL", payload: { phase: "opening", turns: { pro: "P" }, deadline: "2026-11-15T12:00:15Z" } },
    { type: "READY_STATE", payload: { phase: "opening", ready: ["both"], deadline: "2026-11-15T12:00:05Z" } },
    { type: "MATCH_RESULT", payload: { winner: "pro", reason: "x", status: "completed", end_reason: "judged", turns: [{ side: "pro", phase: "opening" }] } },
    { type: "MATCH_RESULT", payload: { winner: "pro", reason: "x", status: "completed", end_reason: "judged", arguments: { pro: "P", con: "C" } } }]) {
    assert.throws(() => parseMatchMessage(JSON.stringify(message)));
  }
  assert.throws(() => parseMatchMessage("not JSON"));
});
test("queue status needs a match id only when matched", () => {
  assert.deepEqual(parseQueueStatus({ status: "none" }), { status: "none" });
  assert.deepEqual(parseQueueStatus({ status: "queued" }), { status: "queued", queue: null });
  assert.throws(() => parseQueueStatus({ status: "matched" }));
  assert.throws(() => parseQueueStatus({ status: "unknown" }));
});
test("queue metadata validates the mode, original join time, and elapsed seconds", () => {
  const queue = {
    mode: "daily", model_id: "11111111-1111-4111-8111-111111111111", model_display_name: "Test model",
    joined_at: "2026-11-18T00:00:00Z", elapsed_seconds: 45,
  };
  assert.deepEqual(parseQueueStatus({ status: "queued", queue }), { status: "queued", queue });
  const quick = { ...queue, mode: "quick", model_id: null, model_display_name: null };
  assert.deepEqual(parseQueueStatus({ status: "queued", queue: quick }), { status: "queued", queue: quick });
  for (const invalid of [{ mode: "competitive" }, { model_id: 1 }, { joined_at: "yesterday" }, { elapsed_seconds: -1 }, { elapsed_seconds: 0.5 }]) {
    assert.throws(() => parseQueueStatus({ status: "queued", queue: { ...queue, ...invalid } }));
  }
  assert.throws(() => parseQueueStatus({ status: "queued", queue: null }));
});
test("stats reject impossible totals and rates", () => {
  const empty = { points: 0, debates_played: 0, wins: 0, win_rate: null, recent_form: [] };
  assert.deepEqual(parseArenaStats(empty), empty);
  for (const bad of [{ points: -1 }, { win_rate: 101 }, { wins: 1.5 }, { recent_form: ["X"] }]) {
    assert.throws(() => parseArenaStats({ ...empty, ...bad }));
  }
});
test("game parser validates game options and side labels adapt", () => {
  const games = parseGames([
    { id: "Debate", name: "Debate", description: "Argue.", side_names: ["pro", "con"], has_positions: true, topic_label: "Topic", output_label: "argument" },
    { id: "Poem", name: "Poem", description: "Poetry.", side_names: ["Player 1", "Player 2"], has_positions: false, topic_label: "Theme", output_label: "poem" },
  ]);
  assert.equal(games.length, 2);
  assert.throws(() => parseGames([{ id: "Poem" }]));
  assert.equal(formatSideLabel("pro", "Debate"), "pro");
  assert.equal(formatSideLabel("pro", "Poem"), "Player 1");
  assert.equal(formatSideLabel("con", "Poem"), "Player 2");
  assert.equal(getGameMeta("Short Story").output_label, "story");
  const poemState = parseMatchMessage(JSON.stringify({ ...state, payload: { ...state.payload, game: "Poem" } }));
  assert.equal(poemState.type === "MATCH_STATE" && poemState.payload.game, "Poem");
  const fallbackState = parseMatchMessage(JSON.stringify(state));
  assert.equal(fallbackState.type === "MATCH_STATE" && fallbackState.payload.game, "Debate");
});

test("arena participants are optional and carry players and Elo when sent", () => {
  const user = { id: "u1", tag: "rooster", username: "Rooster", avatar_url: null };
  const parsed = parseMatchMessage(JSON.stringify({ ...state, payload: { ...state.payload, participants: [
    { user_id: "u1", side: "pro", user, elo: 1016, chicken: { color: "mint", shape: "tall", hat: "crown" } }, { user_id: "u2", side: "con", user: null, elo: null },
  ] } }));
  assert.equal(parsed.type, "MATCH_STATE");
  if (parsed.type !== "MATCH_STATE") return;
  // League, title, and frame arrived with US9; a server without them reads as none.
  const none = { league: null, title: null, frame: null };
  // A BYOM model's chicken; none (a cloud model, drawn as a robot) is null.
  assert.deepEqual(parsed.payload.participants, [{ user_id: "u1", side: "pro", user, elo: 1016, ...none, chicken: { color: "mint", shape: "tall", hat: "crown" } },
    { user_id: "u2", side: "con", user: null, elo: null, ...none, chicken: null }]);
  const older = parseMatchMessage(JSON.stringify(state));
  assert.deepEqual(older.type === "MATCH_STATE" && older.payload.participants, []);

  const result = { winner: "pro", reason: "x", status: "completed", end_reason: "judged", turns: [{ side: "pro", phase: "opening", content: "P" }, { side: "con", phase: "rebuttal", content: "C" }] };
  const rated = parseMatchMessage(JSON.stringify({ type: "MATCH_RESULT", payload: { ...result, participants: [
    { user_id: "u1", side: "pro", elo_before: 1000, elo_after: 1016 }, { user_id: "u2", side: "con", elo_before: null, elo_after: null },
  ] } }));
  assert.deepEqual(rated.type === "MATCH_RESULT" && rated.payload.participants.map(p => p.elo_after), [1016, null]);
  for (const participants of [{}, [{ user_id: "u1", side: "other" }], [{ user_id: "u1", side: "pro", elo_before: "1000", elo_after: 1016 }]]) {
    assert.throws(() => parseMatchMessage(JSON.stringify({ type: "MATCH_RESULT", payload: { ...result, participants } })));
  }
  assert.throws(() => parseMatchMessage(JSON.stringify({ ...state, payload: { ...state.payload, participants: [{ user_id: "u1", side: "pro", user: { id: 1 }, elo: 1 }] } })));
});

const scorecard = {
  argument_quality: { pro: 5, con: 2 },
  support_for_claims: { pro: 4, con: 0 },
  weighing_and_persuasiveness: { pro: 4, con: 3 },
  clarity_and_structure: { pro: 3, con: 3 },
};

test("live and saved verdicts validate both sides of every category", () => {
  const payload = { winner: "pro", reason: "Clearer reasoning", status: "completed", end_reason: "judged", turns: [{ side: "pro", phase: "opening", content: "P" }, { side: "con", phase: "rebuttal", content: "C" }] };
  const detail = {
    id: "m1", topic: "A topic", status: "completed", winner_side: "pro", end_reason: "judged",
    challenge_day: null, you: "pro", outcome: "win", model: "Arena", participants: [], ended_at: "2026-11-22T00:00:00Z",
    pro_position: "P", con_position: "C", verdict_reasoning: "Clearer reasoning", turns: [],
  };
  const live = (fields = {}) => parseMatchMessage(JSON.stringify({ type: "MATCH_RESULT", payload: { ...payload, ...fields } }));
  for (const value of [scorecard, null, undefined]) {
    const result = live({ scorecard: value });
    assert.equal(result.type, "MATCH_RESULT");
    assert.deepEqual(result.payload.scorecard, value ?? null);
    assert.deepEqual(parseMatchDetail({ ...detail, scorecard: value }).scorecard, value ?? null);
  }
  for (const invalid of [{ argument_quality: scorecard.argument_quality }, ...[false, 5.5, -1, "4"].map(pro => ({ ...scorecard, argument_quality: { pro, con: 2 } }))]) {
    assert.throws(() => live({ scorecard: invalid }));
    assert.throws(() => parseMatchDetail({ ...detail, scorecard: invalid }));
  }
});

test("profile accepts fractional averages and hides them on a blocked profile", () => {
  const profile = {
    id: "u1", tag: "rooster", username: null, avatar_url: null, ratings: [], is_friend: false, friend_request: null,
    is_blocked: false, read_blocked: false, points: 12, streak: 1, rank: 1,
  };
  const score_averages = {
    match_count: 2, total: 14.5,
    categories: { argument_quality: 4.5, support_for_claims: 4, weighing_and_persuasiveness: 4, clarity_and_structure: 2 },
  };
  assert.deepEqual(parseUserProfile({ ...profile, score_averages }).score_averages, score_averages);
  assert.equal(parseUserProfile(profile).score_averages, null);
  assert.equal(parseUserProfile({ ...profile, score_averages, read_blocked: true }).score_averages, null);
  for (const invalid of [{ match_count: 0 }, { total: 21 }, { categories: { ...score_averages.categories, clarity_and_structure: NaN } }]) {
    assert.throws(() => parseUserProfile({ ...profile, score_averages: { ...score_averages, ...invalid } }));
  }
});
