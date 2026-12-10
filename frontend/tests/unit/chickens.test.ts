import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node executes TypeScript directly.
import { DEFAULT_CHICKEN, robotChicken, parseBilcDevices, parseChicken, parseEndpoint, parseUserProfile } from "../../app/lib/protocol.ts";

const device = {
  id: "d1", name: "Desk PC", platform: "linux/amd64", client_version: "0.2.0", model_name: "llama3.2:3b", size_class: "small",
  online: true, status: "idle", last_seen_at: null, created_at: "2026-12-07T00:00:00Z",
};

test("chickens keep known looks and fall back for anything else", () => {
  assert.deepEqual(parseChicken({ color: "mint", shape: "chonk", hat: "cowboy" }), { color: "mint", shape: "chonk", hat: "cowboy" });
  assert.deepEqual(parseChicken({ color: "plaid", shape: "chonk", hat: "sombrero" }), { color: "sunny", shape: "chonk", hat: "none" });
  assert.deepEqual(parseChicken(undefined), DEFAULT_CHICKEN);
});

test("devices list their models, and older servers without them still parse", () => {
  const [withModels] = parseBilcDevices([{ ...device, models: [
    { id: "m1", name: "Lil Llama", local_name: "llama3.2:3b", chicken: { color: "snow", shape: "tiny", hat: "party" }, size_class: "small", hidden: true },
  ] }]);
  assert.equal(withModels.models[0].name, "Lil Llama");
  assert.equal("hidden" in withModels.models[0], false, "a field from older servers is dropped");
  const [older] = parseBilcDevices([device]);
  assert.deepEqual(older.models, []);
  assert.throws(() => parseBilcDevices([{ ...device, models: [{ id: "m1", name: "x", local_name: "x", size_class: "huge" }] }]));
});

test("endpoints and profiles carry chickens", () => {
  const endpoint = parseEndpoint({ id: "e1", name: "Mine", base_url: "https://api.example.com/v1", model: "m", has_key: false,
    last_tested_at: null, last_test_ok: null, created_at: "2026-12-07T00:00:00Z", updated_at: "2026-12-07T00:00:00Z", chicken: { color: "ember", shape: "round", hat: "top" } });
  assert.equal(endpoint.chicken.color, "ember");

  const profile = {
    id: "u1", tag: "ryan", username: "Ryan", avatar_url: null, ratings: [], read_blocked: false, is_blocked: false, is_friend: false,
    friend_request: null, points: 0, streak: 0, rank: null, score_averages: null,
    models: [
      { id: "m1", kind: "device", name: "Lil Llama", model: "llama3.2:3b", chicken: { color: "mint", shape: "round", hat: "none" }, device_name: "Desk PC", wins: 3, losses: 1 },
      { id: "e1", kind: "endpoint", name: "Groq", model: "llama-3.1-8b", chicken: { color: "sky", shape: "tall", hat: "cap" }, device_name: null },
      { id: "x", kind: "spaceship", name: "?", model: "?" },
      { kind: "device", name: "no id", model: "?" },
    ],
  };
  const parsed = parseUserProfile(profile);
  assert.deepEqual(parsed.models.map(model => [model.kind, model.name, model.device_name]), [["device", "Lil Llama", "Desk PC"], ["endpoint", "Groq", null]]);
  assert.deepEqual(parsed.models.map(model => [model.wins, model.losses]), [[3, 1], [0, 0]], "an older server's models have no record yet");
  assert.deepEqual(parseUserProfile({ ...profile, models: undefined }).models, []);
});

test("a cloud model's robot chicken keeps one color per seed and varies across seeds", () => {
  assert.deepEqual(robotChicken("u1:pro"), robotChicken("u1:pro"));
  const colors = new Set(["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"].map(seed => robotChicken(`${seed}:con`).color));
  assert.ok(colors.size > 1);
  assert.equal(robotChicken("x").shape, "round");
});
