import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node executes TypeScript directly.
import { cosmeticKind, cosmeticName, leagueNote, nextTier, tierFrame, tierRank, toNextTier, TIER_FLOOR } from "../../app/lib/leagues.ts";
// @ts-expect-error Node executes TypeScript directly.
import { parseCosmetics, parseEndpoint, parseEndpointCheck, parseLeaderboard, parseMatchMessage } from "../../app/lib/protocol.ts";

test("league floors and order mirror the server", () => {
  assert.deepEqual(TIER_FLOOR, { bronze: 0, silver: 925, gold: 1050, platinum: 1150, diamond: 1250, champion: 1400 });
  assert.equal(tierRank(null), -1);
  assert.ok(tierRank("champion") > tierRank("diamond"));
  assert.equal(nextTier("gold"), "platinum");
  assert.equal(nextTier("champion"), null);
  assert.equal(toNextTier("gold", 1100), 50);
  assert.equal(toNextTier("champion", 1500), null);
});

test("league notes cover placement, demotion risk, and progress", () => {
  assert.equal(leagueNote({ league: null, league_at_risk: false, placement_left: 2, elo: 1000 }), "Placing: 2 more debates");
  assert.equal(leagueNote({ league: null, league_at_risk: false, placement_left: 1, elo: 1000 }), "Placing: 1 more debate");
  assert.match(leagueNote({ league: "gold", league_at_risk: true, placement_left: 0, elo: 1040 }), /Demotion risk/);
  assert.equal(leagueNote({ league: "silver", league_at_risk: false, placement_left: 0, elo: 1000 }), "50 Elo to Gold");
  assert.equal(leagueNote({ league: "champion", league_at_risk: false, placement_left: 0, elo: 1450 }), "Top league");
});

test("cosmetic IDs name themselves and frames parse by tier and style", () => {
  assert.equal(cosmeticName("title.cloud.gold"), "Gold Debater");
  assert.equal(cosmeticName("title.byom.platinum"), "Platinum Builder");
  assert.equal(cosmeticName("title.byom.champion"), "BYOM Champion");
  assert.equal(cosmeticName("title.devils-advocate"), "Devil's Advocate");
  assert.equal(cosmeticName("frame.diamond.aura"), "Diamond Aura");
  assert.equal(cosmeticName("frame.twin"), "Twin");
  assert.equal(cosmeticName("frame.mythic.aura"), null);
  assert.deepEqual(tierFrame("frame.silver.crest"), { tier: "silver", style: "crest" });
  assert.equal(tierFrame("frame.ember"), null);
  assert.equal(tierFrame("frame.silver.halo"), null);
  assert.equal(tierFrame(null), null);
  assert.equal(cosmeticKind("title.rookie"), "title");
  assert.equal(cosmeticKind("frame.sun"), "frame");
});

test("leaderboard ratings carry leagues and tolerate servers without them", () => {
  const user = { id: "u1", tag: "eggbert", username: null, avatar_url: null };
  const [entry] = parseLeaderboard([{ rank: 1, user, rating: { ladder: "cloud-arena", elo: 1100, games_played: 5, wins: 4, losses: 1,
    league: "gold", peak_league: "platinum", league_at_risk: true, placement_left: 0 } }]);
  assert.equal(entry.rating.league, "gold");
  assert.equal(entry.rating.peak_league, "platinum");
  assert.equal(entry.rating.league_at_risk, true);
  const [old] = parseLeaderboard([{ rank: 1, user, rating: { ladder: "x", elo: 1000, games_played: 1, wins: 1, losses: 0 } }]);
  assert.deepEqual([old.rating.league, old.rating.peak_league, old.rating.league_at_risk, old.rating.placement_left], [null, null, false, 0]);
  const [odd] = parseLeaderboard([{ rank: 1, user, rating: { ladder: "x", elo: 1000, games_played: 1, wins: 1, losses: 0, league: "mythic" } }]);
  assert.equal(odd.rating.league, null);
});

test("match results report league changes and unlocks", () => {
  const message = parseMatchMessage(JSON.stringify({ type: "MATCH_RESULT", payload: {
    winner: "pro", reason: "r", status: "completed", end_reason: "judged", turns: [{ side: "pro", phase: "opening", content: "a" }], scorecard: null,
    participants: [{ user_id: "u1", side: "pro", elo_before: 1040, elo_after: 1056, league_before: "silver", league_after: "gold",
      league_at_risk: false, placement_left: 0, unlocks: ["title.cloud.gold", 7, "frame.gold.band"] }],
  } }));
  assert.equal(message.type, "MATCH_RESULT");
  const [change] = message.payload.participants;
  assert.deepEqual([change.league_before, change.league_after, change.unlocks], ["silver", "gold", ["title.cloud.gold", "frame.gold.band"]]);
});

test("match state introduces each player's league, title and frame", () => {
  const message = parseMatchMessage(JSON.stringify({ type: "MATCH_STATE", payload: {
    model_display_name: "M", topic: { topic: "t", pro_position: "p", con_position: "c" }, you: "pro", deadline: null,
    participants: [{ user_id: "u1", side: "pro", user: null, elo: 1000, league: "diamond", title: "Wordsmith", frame: "frame.sky" }],
  } }));
  assert.equal(message.type, "MATCH_STATE");
  assert.deepEqual(message.payload.participants.map(({ league, title, frame }) => [league, title, frame]), [["diamond", "Wordsmith", "frame.sky"]]);
});

test("cosmetics and endpoints parse strictly", () => {
  const cosmetics = parseCosmetics({ title: "title.rookie", frame: null, items: [
    { id: "title.rookie", kind: "title", name: "Rookie", tier: null, ladder: null, owned: true },
    { id: "frame.gold.band", kind: "frame", name: "Gold Band", tier: "gold", ladder: null, owned: false },
  ] });
  assert.equal(cosmetics.items.length, 2);
  assert.throws(() => parseCosmetics({ title: null, frame: null, items: [{ id: "x", kind: "hat", name: "X", tier: null, ladder: null, owned: true }] }));

  const endpoint = { id: "e1", name: "Mine", base_url: "https://api.example.com/v1", model: "m", has_key: true,
    last_tested_at: null, last_test_ok: null, created_at: "2026-12-07T00:00:00Z", updated_at: "2026-12-07T00:00:00Z" };
  const parsed = parseEndpoint({ ...endpoint, api_key: "should never be kept" });
  assert.equal("api_key" in parsed, false);
  assert.throws(() => parseEndpoint({ ...endpoint, has_key: "yes" }));
  assert.deepEqual(parseEndpointCheck({ ok: false, code: "ENDPOINT_TIMEOUT", detail: "Slow.", latency_ms: null }),
    { ok: false, code: "ENDPOINT_TIMEOUT", detail: "Slow.", latency_ms: null });
});
