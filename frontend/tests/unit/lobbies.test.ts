import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node executes the TypeScript source directly; Next disallows .ts imports.
import { parseFriendPage, parseLobby, parseMatchMessage, parseSocialMessage, parseTopicPage } from "../../app/lib/protocol.ts";
// @ts-expect-error Node executes the TypeScript source directly; Next disallows .ts imports.
import { getJudgeRubric, JUDGE_RUBRIC } from "../../app/lib/judge-rubric.ts";

const host = { id: "11111111-1111-4111-8111-111111111111", tag: "host_hen", username: null, avatar_url: null };
const guest = { id: "22222222-2222-4222-8222-222222222222", tag: "guest_hen", username: "Guest", avatar_url: null };
const lobby = {
  id: "33333333-3333-4333-8333-333333333333", host_id: host.id,
  members: [{ user: host, joined_at: "2026-12-09T12:00:00Z" }, { user: guest, joined_at: "2026-12-09T12:01:00Z" }],
  seats: [{ user_id: host.id, model: { kind: "cloud", id: "m", name: "Cloud", chicken: null } }, { user_id: null, model: null }],
  topic: { kind: "custom", topic_id: null, topic: { category: "Custom", topic: "Is cereal soup?", pro_position: "For", con_position: "Against" } },
  invited: [], messages: [{ id: "x", sender: guest, text: "<b>hi</b>", sent_at: "2026-12-09T12:02:00Z" }],
  match_id: null, created_at: "2026-12-09T12:00:00Z",
};

test("a lobby parses, keeping chat as literal text", () => {
  const parsed = parseLobby(lobby);
  assert.equal(parsed.game, "Debate");
  assert.equal(parseLobby({ ...lobby, game: "Poem" }).game, "Poem");
  assert.equal(parsed.seats[0].model?.name, "Cloud");
  assert.equal(parsed.topic.topic?.topic, "Is cereal soup?");
  assert.equal(parsed.messages[0].text, "<b>hi</b>");
  assert.throws(() => parseLobby({ ...lobby, seats: [lobby.seats[0]] }));
  assert.throws(() => parseLobby({ ...lobby, topic: { kind: "made-up", topic_id: null, topic: null } }));
});

test("topic pages carry game and judge rubrics adapt per game", () => {
  const page = parseTopicPage({
    items: [
      { id: "1", category: "Nature", game: "Poem", topic: "Rain", pro_position: "", con_position: "" },
      { id: "2", category: "Tech", topic: "AI", pro_position: "For", con_position: "Against" },
    ],
    next_offset: null,
  });
  assert.deepEqual(page.items.map((item: { game: string }) => item.game), ["Poem", "Debate"]);
  assert.equal(getJudgeRubric("Debate").argument_quality.label, JUDGE_RUBRIC.argument_quality.label);
  assert.equal(getJudgeRubric("Poem").argument_quality.label, "Poetic craft");
  assert.equal(getJudgeRubric("Short Story").clarity_and_structure.label, "Pacing and structure");
  assert.equal(getJudgeRubric("Unknown").argument_quality.label, JUDGE_RUBRIC.argument_quality.label);
});

test("every social message parses", () => {
  const messages = [
    { type: "SOCIAL_READY", payload: { online_friends: [guest.id], lobby, invites: [] } },
    { type: "FRIEND_PRESENCE", payload: { user_id: guest.id, online: false } },
    { type: "LOBBY_INVITE", payload: { lobby_id: lobby.id, host, members: 2, expires_at: "2026-12-09T12:02:00Z" } },
    { type: "LOBBY_INVITE_CLOSED", payload: { lobby_id: lobby.id } },
    { type: "LOBBY_UPDATE", payload: lobby },
    { type: "LOBBY_CHAT", payload: { lobby_id: lobby.id, message: lobby.messages[0] } },
    { type: "LOBBY_MATCH", payload: { lobby_id: lobby.id, match_id: "m", players: [host.id, guest.id] } },
    { type: "LOBBY_REMOVED", payload: { lobby_id: lobby.id, reason: "kicked" } },
    { type: "HEARTBEAT", payload: { ts: 1 } },
  ];
  for (const message of messages) assert.equal(parseSocialMessage(JSON.stringify(message)).type, message.type);
  assert.throws(() => parseSocialMessage(JSON.stringify({ type: "LOBBY_REMOVED", payload: { lobby_id: lobby.id, reason: "exploded" } })));
});

test("friends carry presence, offline when the server doesn't say", () => {
  const page = parseFriendPage({ items: [{ ...guest, online: true }, host], next_offset: null });
  assert.deepEqual(page.items.map((friend: { online: boolean }) => friend.online), [true, false]);
});

test("a spectator's match state has no side; a player's must", () => {
  const topic = { category: "Custom", topic: "T", pro_position: "P", con_position: "C" };
  const watching = parseMatchMessage(JSON.stringify({ type: "MATCH_INTRO", payload: {
    model_display_name: "Watching this match", topic, you: null, spectating: true, custom: true, deadline: null, challenge: null, participants: [] } }));
  assert.equal(watching.type, "MATCH_INTRO");
  if (watching.type === "MATCH_INTRO") assert.deepEqual([watching.payload.you, watching.payload.spectating, watching.payload.custom], [null, true, true]);
  assert.throws(() => parseMatchMessage(JSON.stringify({ type: "MATCH_INTRO", payload: {
    model_display_name: "Model", topic, you: null, deadline: null, challenge: null } })));
});

test("a lobby's judge is the host's endpoint or null for the site's judge", () => {
  assert.equal(parseLobby(lobby).judge, null);
  const judge = { kind: "endpoint", id: "e1", name: "My judge", chicken: { color: "sky", shape: "tall", hat: "cap" } };
  assert.deepEqual(parseLobby({ ...lobby, judge }).judge, judge);
});
