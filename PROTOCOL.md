# Protocol

The single source of truth for every contract between components. Server, frontend, and BILC must match this file. Change it first, then the code, in the same PR.

Everything here is PLANNED unless marked **(implemented)**. Remove a PLANNED status by marking the item (implemented) when it ships.

## Channels

| From → To | Transport | Auth |
|---|---|---|
| Web → Server | REST | Session cookie |
| Web ↔ Engine | WebSocket, one per match | Session cookie |
| Web ↔ Server (social) | WebSocket, one per signed-in tab | Session cookie |
| BILC → Server | REST | Pairing code / refresh token |
| BILC ↔ Server | WebSocket, one per device | Bearer access JWT |
| Server → cloud provider | OpenAI Chat Completions, SSE stream | Provider API key (env) |
| BILC → local model | OpenAI Chat Completions, SSE stream | None (localhost) |

## Conventions

- **API host.** The backend is deployed on a dedicated hostname (e.g. `https://api.domain.com`); paths below are relative to that origin and have no `/api` prefix.
- **Versioning.** Versioned REST routes live under `/v1`; `/health` and `/auth/*` remain unversioned. WebSockets carry an integer `protocol_version` (currently `1`) in their first message. Additive optional fields do not bump versions; anything else bumps `protocol_version` and, for REST, adds `/v2` next to `/v1`. The server supports the current and previous version. BILC also sends its semver `client_version`; the server rejects versions below `min_supported_version`.
- **Receivers ignore unknown fields.** Unknown WebSocket `type` → reply `ERROR` `UNKNOWN_TYPE`; do not close.
- **JSON** everywhere, `snake_case` keys, timestamps ISO 8601 UTC strings, UUID IDs everywhere (serialized as strings).
- **Default auth is required.** Rows marked `public` are the only exceptions.
- **REST errors** use one envelope, compatible with FastAPI's `detail`:
  `{ "code": str, "detail": str }`. Validation failures add `errors: list`. Existing `/auth` routes still return FastAPI's default `{ "detail": str }` until a global exception handler is added.

### Error codes

| Code | HTTP | WS close | Meaning |
|---|---|---|---|
| `UNAUTHENTICATED` | 401 | 4401 | No/expired session or JWT |
| `FORBIDDEN` | 403 | 4403 | Authenticated but not allowed (not a participant, revoked device) |
| `NOT_FOUND` | 404 | — | Missing, or hidden from this user |
| `VALIDATION_ERROR` | 422 | — | Bad request body/params |
| `BODY_TOO_LARGE` | 413 | — | Request body exceeds the route's byte limit (implemented) |
| `BAD_MESSAGE` | — | — | WS message failed validation (no close) |
| `UNKNOWN_TYPE` | — | — | Unrecognized WS `type` (no close) |
| `ALREADY_QUEUED`, `IN_MATCH` | 409 | — | Matchmaking conflicts |
| `ASYNC_NOT_AVAILABLE` | 409 | — | The caller can't post an asynchronous challenge: they aren't waiting in the Cloud or Quick Queue, or haven't waited 120 s yet (implemented) |
| `ASYNC_ALREADY_PENDING` | 409 | — | The caller already has an asynchronous challenge waiting for an opponent (implemented) |
| `ASYNC_IN_PLAY` | 409 | — | Someone is answering the caller's challenge right now, so it can't be withdrawn (implemented) |
| `TAG_INVALID` | 422 | — | Tag breaks the format rule (implemented) |
| `TAG_NOT_ALLOWED` | 422 | — | Tag fails the profanity filter (implemented) |
| `TAG_TAKEN` | 409 | — | Tag already used by someone, ignoring case (implemented) |
| `TAG_ALREADY_SET` | 409 | — | Caller already has a tag; tags never change (implemented) |
| `TAG_REQUIRED` | 403 | — | Caller must set a tag first (implemented) |
| `AVATAR_INVALID` | 422 | — | Upload isn't a PNG, JPEG, or WebP image, is over 2 MB or 25 megapixels, or is corrupt (implemented) |
| `AVATAR_UPLOAD_TIMEOUT` | 408 | — | The profile picture body did not arrive within 20 seconds (implemented) |
| `CHALLENGE_ALREADY_COMPLETED` | 409 | — | Caller already completed today's daily challenge (implemented) |
| `CONVERSATION_INVALID` | 422 | — | Tips chat turns don't alternate starting and ending with the player (implemented) |
| `CONVERSATION_TOO_LONG` | 422 | — | Tips chat over 8,000 characters in total (implemented) |
| `MODEL_UNAVAILABLE` | 502 | — | The tips model failed or sent nothing within 30 s (implemented) |
| `USERNAME_INVALID` | 422 | — | Username is blank after trimming, over 32 characters, or contains control or invisible formatting characters (implemented) |
| `USERNAME_NOT_ALLOWED` | 422 | — | Username fails the profanity filter (implemented) |
| `BILC_OFFLINE`, `BILC_BUSY` | 409 | — | BYOM device can't take a match: not connected, or already in one (implemented). BILC also sends `BILC_BUSY` as an `ERROR` for a second match or turn |
| `ENDPOINT_INVALID` | 422 | — | A saved endpoint's name, URL, model ID, or key breaks a rule in "Saved endpoints (BYOK)"; `detail` says which (implemented) |
| `ENDPOINT_KEY_REQUIRED` | 422 | — | The URL of an endpoint with a saved key changed without the key being entered again (implemented) |
| `ENDPOINT_LIMIT` | 409 | — | The caller already has 10 saved endpoints (implemented) |
| `BYOK_UNAVAILABLE` | 503 | — | The server has no `BYOK_ENCRYPTION_KEYS`, so it can't save or use API keys (implemented) |
| `COSMETIC_NOT_OWNED` | 422 | — | The title or frame is unknown, of the other kind, or not unlocked by the caller (implemented) |
| `PAIRING_CODE_INVALID` | 400 | — | Wrong, used, or expired pairing code (implemented) |
| `TOKEN_INVALID` | 401 | — | Bad, reused, or expired refresh token, or a revoked or deleted device (reuse revokes the device) (implemented) |
| `UNSUPPORTED_VERSION` | 426 | 4426 | `protocol_version` not supported |
| `BILC_OUTDATED` | 426 | 4426 | `client_version` < `min_supported_version` (implemented on the socket: close reason `BILC_OUTDATED: run bilc update`) |
| `PROMPT_ALREADY_SUBMITTED`, `PROMPT_TOO_LONG` | — | — | Prompt rejected (no close) |
| `SIDE_SELECTION_NOT_OPEN`, `PROMPT_WINDOW_NOT_OPEN` | — | — | Match setup is still waiting for acknowledgments or side assignment (no close) |
| `MODEL_UNAVAILABLE`, `MODEL_ERROR`, `MODEL_TIMEOUT` | — | — | Sent by BILC about the local model (implemented) |
| `HEARTBEAT_TIMEOUT` | — | 4408 | No message within the timeout |
| `REPLACED` | — | 4409 | A newer connection for the same user+match or device |
| `TOPICS_INVALID` | 422 | — | An uploaded topic list has a malformed line (the `detail` names the first one), no topics, or over 1,000 topics; nothing is added (implemented) |
| `FRIEND_SELF` | 422 | — | Players can't send themselves a friend request (implemented) |
| `BLOCK_SELF` | 422 | — | Players can't block themselves (implemented) |
| `INVALID_CREDENTIALS` | 401 | — | Password sign-in failed. Same response for a wrong password, an unknown tag, or an account without a password (implemented) |
| `IN_LOBBY` | 409 | — | The caller is in a custom lobby, so can't queue, or can't create another |
| `LOBBY_FULL` | 409 | — | The lobby already has 8 members |
| `LOBBY_NOT_READY` | 409 | — | Start refused: a seat is empty, a seated player has no model, a model isn't available (device offline or busy, endpoint deleted), a seated player is in a queue or another match, or a match from this lobby is running; `detail` says which. Also a kick of a player in that running match |
| `FRIEND_OFFLINE` | 409 | — | Invites go only to friends who are online |
| `MESSAGE_INVALID` | 422 | — | A chat message is blank after trimming, over 300 characters, or contains control or invisible formatting characters |
| `TOPIC_INVALID` | 422 | — | A custom topic or position is blank, too long, or fails the profanity filter; `detail` says which |
| `RATE_LIMITED` | 429 | — | Too many requests; the response carries a `Retry-After` header in whole seconds (implemented) |
| `INTERNAL` | 500 | 1011 | Server fault; never include internals in `detail` |

### Limits and timings

Server-side constants; clients read deadlines from messages rather than hard-coding them.

| Item | Value |
|---|---|
| Player prompt | ≤ 2000 chars |
| Turn output (implemented) | 160 characters; `max_tokens` 80. The model is told the limit; the server stops reading at 160 and trims to the last complete sentence (or word), which also bounds a BYOM device that ignores `max_tokens` |
| Join acknowledgment deadline (after the engine loads the match) (implemented) | 30 s |
| Side selection deadline (after both players acknowledge) (implemented) | 15 s |
| Matchup reveal (after side assignment) (implemented) | 3 s |
| Prompt deadline (after the matchup reveal) (implemented) | 120 s initially. After the first accepted prompt, the remaining player has the lesser of 60 s and the original time left. |
| Turn: first token / total | 30 s / 90 s |
| Judge total | 120 s |
| Heartbeat interval / timeout | 15 s / 45 s |
| Queue poll interval | 2 s |
| Pairing code TTL (implemented) | 10 min, single use |
| BILC access JWT / refresh token (implemented) | 15 min / 30 days, rotated on every use (each rotation restarts the 30 days) |
| BILC rate limits (implemented) | `POST /v1/bilc/pairing-codes`: a burst of 5 and 5/min per user. `POST /v1/bilc/register`: a burst of 10 and 10/min per client IP. `POST /v1/bilc/token`: a burst of 20 and 20/min per client IP. `GET /v1/bilc/releases/latest`: a burst of 20 and 60/min per client IP |
| Web session (implemented) | 14 days from sign-in, not extended by use; logout ends it immediately |
| REST rate limits, per user (implemented) | Token buckets, each holding a burst and refilling steadily: search, profile lookup, tag availability, the friends list, the friend request list, and the blocked list each allow a burst of 20 and 60/min; sending, accepting, declining, and withdrawing requests, removing friends, and blocking and unblocking share a burst of 10 and 20/min |
| Points and streaks (implemented) | Days are UTC. Only players who finished the match score: both in a judged match, only the winner of a forfeit, nobody in a void. +10 for finishing, +10 for winning, +50 for the day's challenge (once per UTC day, counted only if the match ends that same day), and +25 at every 7th consecutive day. A finished match on a new UTC day extends the streak if the previous one was within 48 h, and otherwise restarts it at 1 |
| Tips chat rate limit (implemented) | A burst of 5 and 10/min per user |
| Asynchronous challenges (implemented) | Debate only: offered after 120 s in the Cloud or Quick Queue for `"Debate"`. A player alone waiting for a Debate in those queues for 10 s answers the oldest waiting challenge. A challenge expires 12 h after it's posted; one being answered that hasn't ended 20 min after it was taken is given up as interrupted. One waiting challenge per player. `POST /v1/match/async` and `DELETE /v1/match/async`: a burst of 5 and 10/min per user |
| Notification rate limits (implemented) | Listing and marking read: a burst of 20 and 60/min per user each; the unread count: a burst of 10 and 30/min per user |
| Leaderboard rate limit (implemented) | A burst of 20 and 60/min per user |
| Saved endpoint rate limits (implemented) | Creating and editing share a burst of 10 and 20/min per user; testing a burst of 5 and 10/min per user. Each test waits at most 20 s |
| Match history rate limit (implemented) | A burst of 20 and 60/min per user, on each of the two routes |
| Profile picture rate limits (implemented) | Upload: a burst of 5 and 10/min per user. Viewing pictures: a burst of 100 and 300/min per user, since one page can show 20 |
| Sign-in and signup rate limits (implemented) | `POST /auth/login`: a burst of 10 and 10/min per client IP, then a burst of 4 and 1 per 2 min per IP and tag pair, then a shared burst of 5 and 1/min per tag for browsers without a valid hint for that account. Both tag checks ignore case. `POST /auth/signup`: a burst of 5 and 1/min per client IP |
| Social socket | At most 5 per user (a sixth closes the oldest with 4409). Heartbeat every 15 s, closed after 45 s silent. A user goes offline 10 s after their last social socket closes. Each socket's outgoing queue holds 256 messages; a client that falls further behind is closed with 4408 |
| Custom lobbies | 8 members; one lobby per user; invites expire after 2 min; chat messages ≤ 300 characters, the last 100 kept for the lobby's life; custom topic ≤ 200 characters, each position ≤ 255; 6 spectators per match |
| Lobby rate limits | Chat: a burst of 5, then 30/min per user. Invites: a burst of 10 and 20/min per user. Creating a lobby: a burst of 5 and 10/min per user. Every other lobby action: a burst of 20 and 60/min per user. `GET /v1/topics`: a burst of 20 and 60/min per user |
| HTTP request body limits (implemented) | 8 KiB by default, 512 KiB for `POST /v1/tips/chat`, and 2.5 MiB for `POST /v1/admin/topics`. The server enforces the byte limit before JSON parsing, including for requests without `Content-Length`. The avatar upload has its own limit and error. |

Rate limits apply per signed-in user on routes that read other users' data or change the friends list, and per IP or tag on sign-in and signup. They're held in server memory, so they reset when the server restarts.

## Shared types

```
UserRead         { id: uuid, email: str|null, tag: str|null, username: str|null, avatar_url: str|null, is_admin: bool }   (implemented; `is_admin`: the account ID is in the configured administrator list, see "REST — admin")
UserPublic       { id: uuid, tag: str|null, username: str|null, avatar_url: str|null }   (implemented)
                 `tag` is the permanent unique identifier, null until set and never changed. `username` is the changeable display name: not unique, null until set; clients show it, falling back to the tag.
UserProfile      UserPublic + { ratings: [Rating], read_blocked: bool, is_friend: bool, friend_request: "sent"|"received"|null, is_blocked: bool, points: int, streak: int, rank: int|null, score_averages: ScoreAverages|null, title: str|null, frame: str|null, models: [ProfileModel] }   (implemented; `models` are the player's BYOM models, see "Chickens"; `title` is the name of the player's equipped title and `frame` the ID of their equipped avatar frame, both null when none (see "Leagues"); `read_blocked` is whether this player has blocked the caller; when true, only `id`, `tag`, and `is_blocked` are real and the rest are blanks (`username` and `avatar_url` null, no ratings, zero points); `is_blocked` is whether the caller has blocked this player; `ratings` contains the player's per-ladder ratings; `is_friend` is whether this player and the caller are friends; `friend_request` is any pending request between them, "sent" by the caller or "received" from this player; `streak` is already 0 if 48 h passed without a finished match; `rank` is the 1-based position by points among tagged players, ties sharing a rank)
                 `score_averages` is null if there are no scored matches or `read_blocked` is true.
ScoreAverages    { match_count: int, total: float, categories: { argument_quality: float, support_for_claims: float,
                   weighing_and_persuasiveness: float, clarity_and_structure: float } }
ArenaStats       { points: int, debates_played: int, wins: int, win_rate: float|null, recent_form: ["W"|"L"] } (implemented; all models and regular/daily matches combined; completed and forfeited matches count, voids do not; win_rate is a percentage, null with no counted matches; recent_form is the latest five counted results, newest first, ordered by ended_at then match ID descending)
Rating           { ladder: str, elo: int, games_played: int, wins: int, losses: int, league: Tier|null, peak_league: Tier|null,
                   league_at_risk: bool, placement_left: int }   (implemented; `ladder` is the ladder's slug; league fields in "Leagues")
Tier             "bronze" | "silver" | "gold" | "platinum" | "diamond" | "champion"
Ladder           { slug: str, display_name: str, kind: "cloud"|"byom" }   (implemented; two ladders: `cloud-arena`, shared by every cloud model, and `byom-arena`, shared by BILC devices and saved endpoints)
Cosmetic         { id: str, kind: "title"|"frame", name: str, tier: Tier|null, ladder: "cloud"|"byom"|null, owned: bool }   (implemented; `tier` null for starters; `ladder` set for tier titles only)
EndpointRead     { id: uuid, name: str, base_url: str, model: str, has_key: bool, last_tested_at: str|null, last_test_ok: bool|null,
                   chicken: Chicken, created_at: str, updated_at: str }   (implemented; owner only; the API key itself is never returned)
Chicken          { color: "sunny"|"snow"|"cocoa"|"ember"|"mint"|"sky"|"lilac"|"night", shape: "round"|"tall"|"chonk"|"tiny",
                   hat: "none"|"top"|"cap"|"crown"|"party"|"cowboy"|"beanie"|"flower" }   (implemented; see "Chickens")
BilcModel        { id: uuid, name: str, local_name: str, chicken: Chicken, size_class: "small"|"medium"|"large" }   (implemented;
                   one model a device offers; `name` is the player's name for it, else `local_name`)
ProfileModel     { id: uuid, kind: "device"|"endpoint", name: str, model: str, chicken: Chicken, device_name: str|null, wins: int, losses: int }   (implemented;
                   `id` is the device model's or endpoint's; `model` is its local name or model ID; `device_name` is set for kind "device"; `wins` and `losses` count completed and forfeited matches this model played, ranked or custom, from when matches began recording it; voids count as neither)
EndpointCheck    { ok: bool, code: str|null, detail: str, latency_ms: int|null }   (implemented; see "Saved endpoints (BYOK)")
ArenaRead        { id: uuid, display_name: str, kind: "provided"|"byom", provider_slug: str|null, model_slug: str|null } (implemented; for "provided", id is the model's UUID, provider_slug is the database provider slug and model_slug is its exact API model ID, independent of display names; these optional identity fields default to null when omitted. They are presentation metadata, never routing instructions. The one "byom" arena, listed last, has both identity fields null and the fixed id in "BYOM arena" below)
GameOption       { id: str, name: str, description: str, side_names: [str, str], has_positions: bool, topic_label: str, output_label: str } (implemented; available match games: "Debate", "Poem", "Historical Event Description", "Short Story", "Movie Summary")
Side             "pro" | "con"
Phase            "opening" | "rebuttal" | "closing"   (matches play `opening` then `rebuttal`, shown as "Response"; `closing` is unused)
MatchStatus      "waiting_for_players" | "awaiting_prompts" | "in_progress" | "judging"
               | "completed" | "forfeited" | "voided"
EndReason        "judged" | "no_show" | "no_prompt" | "resigned" | "model_failure" | "judge_failure"
Participant      { side: Side, user: UserPublic|null, elo_before: int|null, elo_after: int|null }   (`user` is null once the player deleted their account; Elo is null unless the match changed ratings)
Turn             { id: uuid, index: int, side: Side, phase: Phase, content: str, truncated: bool }   (`truncated`: the 2000-char limit cut it off)
MatchSummary     { id: uuid, game: str, topic: str|null, status: MatchStatus, winner_side: Side|null, end_reason: EndReason,
                   challenge_day: str|null, custom: bool, you: Side, outcome: "win"|"loss"|"void", model: str|null,
                   participants: [Participant], ended_at: str }   (implemented; `game` names the match mode such as "Debate" or "Poem"; `custom`: played from a custom lobby, unranked (see "Custom lobbies"); `you` and `outcome` are the caller's, and `model` is the one the caller used, so an opponent's BYOM model stays private; `topic` is null if the topic was removed, `model` if it wasn't recorded)
CategoryScore    { pro: int, con: int } (each 0–5)
Scorecard        { argument_quality: CategoryScore, support_for_claims: CategoryScore,
                   weighing_and_persuasiveness: CategoryScore, clarity_and_structure: CategoryScore }
MatchRead        MatchSummary + { pro_position: str|null, con_position: str|null, verdict_reasoning: str|null,
                   scorecard: Scorecard|null, turns: [Turn] } (implemented; never includes player prompts)
Friend           UserPublic + { online: bool }   (`online`: see "WebSocket — social")
LobbyModel       { kind: "cloud"|"device"|"endpoint", id: uuid, name: str, chicken: Chicken|null }   (`id` is the cloud model's, device model's, or endpoint's; `name` the model's display name, the device model's name, or the endpoint's name; `chicken` null for cloud)
ListedTopic      { id: uuid, category: str, game: str, topic: str, pro_position: str, con_position: str }
LobbyTopic       { kind: "random"|"listed"|"custom", topic_id: uuid|null, topic: { category, topic, pro_position, con_position }|null }   (`topic` null for random, picked when the match starts; `topic_id` set for listed)
LobbySeat        { user_id: uuid|null, model: LobbyModel|null }
LobbyMember      { user: UserPublic, joined_at: str }
LobbyMessage     { id: uuid, sender: UserPublic, text: str, sent_at: str }
Lobby            { id: uuid, host_id: uuid, game: str, members: [LobbyMember], seats: [LobbySeat, LobbySeat], topic: LobbyTopic,
                   invited: [UserPublic], messages: [LobbyMessage], match_id: uuid|null, judge: LobbyModel|null, created_at: str }
                   (`judge`: the host's saved endpoint chosen to judge, null for the site's judge; `members` in join order, which is also the order host passes in; `invited`: pending invites, shown to every member; `messages`: up to the last 100, oldest first; `match_id`: the lobby's running match, else null)
LobbyInvite      { lobby_id: uuid, host: UserPublic, members: int, expires_at: str }
BilcDevice       { id: uuid, name: str, platform: str, client_version: str, model_name: str|null, models: [BilcModel],
                   size_class: "small"|"medium"|"large"|null, online: bool, status: "offline"|"idle"|"busy",
                   last_seen_at: str|null, created_at: str }   (implemented; `models` are the models it offered in its last `HELLO`, default first, removed ones included; `model_name` is `HELLO.model.name`, null until the device first connects; `size_class` is from the live connection's `HELLO`, else the last one stored (see "BYOM arena"); `online` means its socket finished `HELLO`; `status` is `busy` while reserved for a match, which outlasts a dropped socket; `last_seen_at` is the last pairing, token refresh, or `HELLO`)
AsyncChallenge   { id: uuid, topic: { category, topic, pro_position, con_position }|null, side: Side, model_display_name: str|null,
                   status: "waiting"|"in_play", created_at: str, expires_at: str }   (implemented; the caller's own only, never the prompt;
                   `id` becomes the match ID once answered; `topic` is null if it was removed)
Notification     { id: uuid, kind: "async_result"|"async_expired"|"async_interrupted", match_id: uuid|null,
                   outcome: "win"|"loss"|"void"|null, topic: str|null, read: bool, created_at: str }   (implemented; the caller's own only;
                   `match_id` and `outcome` are set for `async_result`, from the caller's side; `topic` is the debate's topic text)
```

Player prompts are never returned by any endpoint or message except to their author. An asynchronous challenge's prompt is the one prompt the server stores: encrypted, and only until its match ends or it expires (see "Asynchronous challenges").

## REST — web client

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/health` | public | — | `{ status: "healthy" }` (implemented) |
| GET | `/auth/google/login` | public | — | 302 to Google (implemented) |
| GET | `/auth/google/callback` | public | OAuth params | Redirect to `FRONTEND_URL` on success; starts a server-side session and sets the session cookie. Cancelled or rejected OAuth and invalid identity data (including an unverified email) redirect to `FRONTEND_URL/login` without starting a session (implemented) |
| GET | `/auth/me` | session | — | `UserRead`. This is how clients validate a stored session: 401 if the cookie is missing, forged, expired, or logged out (implemented) |
| POST | `/auth/signup` | public | `{ tag: str, username: str, email?: str (≤ 320), password: str (8–128) }`. `tag` and `username` follow their rules above | 204 and sets the session cookie; `TAG_*` and `USERNAME_*` errors; 422 for a malformed body (implemented) |
| POST | `/auth/login` | public | `{ tag: str (≤ 64, ignoring case), password: str (1–128) }`. Sign-in uses the tag, never the username, since usernames change and repeat | 204 and sets the session cookie; 401 `INVALID_CREDENTIALS` (implemented) |
| POST | `/auth/logout` | public | — | 204. Deletes the session, closes its social WebSockets, and clears its cookie. Other sessions stay signed in (implemented) |
| PUT | `/v1/users/me/tag` | session | `{ tag: str }` (3–24 chars, `[a-zA-Z0-9_]`, unique ignoring case) | `UserRead`; sets the tag once, then `TAG_ALREADY_SET` (implemented) |
| PUT | `/v1/users/me/avatar` | session | Raw image body (PNG, JPEG, or WebP, ≤ 2 MB, received within 20 s) | `UserRead`; re-encoded to a 256×256 WebP with metadata removed; `avatar_url` becomes `/v1/users/{id}/avatar?v=…`, relative to the backend, with a new `v` on every upload; 422 `AVATAR_INVALID` or 408 `AVATAR_UPLOAD_TIMEOUT` (implemented) |
| DELETE | `/v1/users/me/avatar` | session | — | `UserRead` with `avatar_url: null`; the Google picture returns at the next Google sign-in (implemented) |
| GET | `/v1/users/{id}/avatar` | session | `{id}: uuid` | The WebP image, `Cache-Control: private, max-age=31536000, immutable`; 404 `NOT_FOUND` without an upload (implemented) |
| DELETE | `/v1/users/me` | session | — | 204; permanently deletes the caller: leaves any queue, forfeits a live match if judging hasn't started (`resigned`, unrated), deletes the user with their sessions, friendships, friend requests, and blocks (both directions), and clears the cookie. A match already being judged proceeds to judging. Signing in with Google again creates a new account (implemented) |
| PATCH | `/v1/users/me` | session | `{ username?: str, email?: str\|null }`; supply at least one field. Username is 1–32 chars after trimming. Email must be a valid address, or null to clear it | `UserRead`; updates the supplied fields together for the caller. Email is private account information. Google sign-in uses the Google subject and only imports email when creating the account. Invalid bodies return 422. Invalid display names use `USERNAME_*` errors (implemented) |
| GET | `/v1/users/tag-availability` | session | `?tag=` (≤ 64 chars) | `{ available: bool, code: str\|null, detail: str\|null }`; `code` is one of the `TAG_*` errors above when unavailable (implemented) |
| GET | `/v1/users/search` | session | `?q=` (1–64 chars), `?limit=` (1–50, default 20), `?offset=` (≥ 0, default 0) | `{ items: [UserPublic], next_offset: int\|null }`; matches tag or username, only users with a tag; ranked exact tag, exact username, then prefix, contains, and fuzzy (trigram word similarity) on either, all ignoring case; `next_offset` is null on the last page; a blank `q` returns no items (implemented) |
| GET | `/v1/users/by-tag/{tag}` | session | `{tag}`: ignoring case | `UserProfile`; 404 `NOT_FOUND` if no user has that tag (implemented) |
| GET | `/v1/users/me/arena-stats` | session | — | `ArenaStats`, for the caller only (implemented) |
| GET | `/v1/users/me/cosmetics` | session | — | `{ items: [Cosmetic], title: str\|null, frame: str\|null }`: every title and frame, which the caller owns, and the equipped IDs (implemented) |
| PUT | `/v1/users/me/cosmetics` | session | `{ title?: str\|null, frame?: str\|null }` (IDs ≤ 64; supply at least one; null shows none) | Same as GET; 422 `COSMETIC_NOT_OWNED` (implemented) |
| GET | `/v1/endpoints` | session | — | `[EndpointRead]`: the caller's own saved endpoints, oldest first (implemented) |
| POST | `/v1/endpoints` | session | `{ name: str, base_url: str, model: str, api_key?: str\|null }` | 201 `EndpointRead`; `ENDPOINT_INVALID`, `ENDPOINT_LIMIT`, `BYOK_UNAVAILABLE` (implemented) |
| PATCH | `/v1/endpoints/{id}` | session | `{ name?, base_url?, model?: str, api_key?: str\|null, chicken?: Chicken }`; `api_key: null` removes the key | `EndpointRead`, untested again unless only `chicken` changed; `ENDPOINT_INVALID`, `ENDPOINT_KEY_REQUIRED`, `BYOK_UNAVAILABLE`; 404 `NOT_FOUND` for anyone else's (implemented) |
| DELETE | `/v1/endpoints/{id}` | session | `{id}: uuid` | 204; deletes it with its key; 404 `NOT_FOUND` for anyone else's (implemented) |
| POST | `/v1/endpoints/{id}/test` | session | `{id}: uuid` | `EndpointCheck` after one short streamed completion; the result is saved as `last_test_ok` (implemented) |
| GET | `/v1/users/{id}` | session | `{id}: uuid` | `UserProfile` |
| GET | `/v1/users/{id}/matches` | session | `{id}: uuid`, `limit` 1–50 (default 20), `offset` ≥ 0 (default 0) | `{ items: [MatchSummary], next_offset: int\|null }`, finished matches, newest first. Your own only: 404 `NOT_FOUND` for anyone else's, until profile privacy settings decide who else may see it (implemented) |
| GET | `/v1/friends` | session | `?limit=` (1–100, default 50), `?offset=` (≥ 0, default 0) | `{ items: [Friend], next_offset: int\|null }`: the caller's own friends only, ordered by tag ignoring case. A player can have any number of friends. No route lists another player's friends (implemented) |
| DELETE | `/v1/friends/{user_id}` | session | `{user_id}: uuid` | 204, also if not a friend. Ends the friendship for both players (implemented) |
| GET | `/v1/friends/requests` | session | `?direction=incoming\|outgoing` (default `incoming`), `?limit=` (1–100, default 50), `?offset=` (≥ 0, default 0) | `{ items: [UserPublic], next_offset: int\|null }`: the caller's own pending requests only, newest first (implemented) |
| PUT | `/v1/friends/requests/{user_id}` | session | `{user_id}: uuid` | `{ is_friend: bool, friend_request: "sent"\|"received"\|null }`. Asks that player to be friends; asking again changes nothing. If they already asked the caller, this accepts and the two are friends; asking a current friend changes nothing. 403 `TAG_REQUIRED` if the caller has no tag; 404 `NOT_FOUND` if no tagged player has that ID or either player has blocked the other; 422 `FRIEND_SELF` for the caller's own ID (implemented) |
| POST | `/v1/friends/requests/{user_id}/accept` | session | `{user_id}: uuid`, the sender | 204; both players are now friends. 404 `NOT_FOUND` if that player has no open request to the caller (implemented) |
| DELETE | `/v1/friends/requests/{user_id}` | session | `{user_id}: uuid` | 204, also if there's no request. Declines a request from that player, or withdraws one sent to them; they can ask again (implemented) |
| GET | `/v1/block` | session | `?limit=` (1–100, default 50), `?offset=` (≥ 0, default 0) | `{ items: [UserPublic], next_offset: int\|null }`: the players the caller has blocked, newest first. Never lists who blocked the caller (implemented) |
| PUT | `/v1/block/{user_id}` | session | `{user_id}: uuid` | 204, also if already blocked. Blocks that player: their profile lookups of the caller return `read_blocked: true`, any friendship and pending requests between the two end, and neither can send the other a request (404 `NOT_FOUND`) until unblocked. 404 `NOT_FOUND` if no tagged player has that ID; 422 `BLOCK_SELF` for the caller's own ID (implemented) |
| DELETE | `/v1/block/{user_id}` | session | `{user_id}: uuid` | 204, also if not blocked. Lifts the caller's own block; a block by the other player stays. Friendships don't come back (implemented) |
| GET | `/v1/ladders` | session | — | `[Ladder]`: the active Cloud ladder, then the active BYOM / BYOK ladder (implemented) |
| GET | `/v1/challenge/today` | session | — | `{ day: date, topic: TopicRead\|null, twist: { title, description, max_chars: int\|null }, reward_points: int, completed: bool, resets_at: datetime }`. The same for everyone each UTC day: the topic is a stable pick from active topics, and the twist rotates (implemented) |
| GET | `/v1/tips` | session | — | `{ tips: [str] }`: the coach's predefined tips (implemented) |
| POST | `/v1/tips/chat` | session | `{ model_id: uuid, messages: [{ role: "user"\|"assistant", content: str (1–2,000) }] }` (1–20 messages, alternating, starting and ending with `user`, ≤ 8,000 characters in total) | 200 `text/plain` stream of the coach's reply (≤ 500 tokens); 404 `NOT_FOUND` for an inactive or unknown model; `CONVERSATION_*` errors; 502 `MODEL_UNAVAILABLE` if the model fails before replying; a failure mid-reply ends the stream with `[The model stopped responding.]`. Nothing is stored (implemented) |
| GET | `/v1/topics` | session | `?q=` (≤ 100 chars; matches topic or category ignoring case), `?game=` (optional game name filter), `?limit=` (1–50, default 20), `?offset=` (≥ 0), `?shuffle=true` | `{ items: [ListedTopic], next_offset: int\|null }`: active topics only, by category then topic, for the custom lobby's picker. With `shuffle`, up to `limit` different matching topics chosen at random in random order on every request; `offset` is ignored and `next_offset` is null (implemented) |
| GET | `/v1/arenas` | session | — | `[ArenaRead]` (active models only, in `arena_models.txt` order, so the first is the default; implemented) |
| GET | `/v1/games` | session | — | `[GameOption]` (supported game modes; implemented) |
| GET | `/v1/ladders/{slug}/leaderboard` | session | `limit` 1–50 (default 20), `offset` ≥ 0 (default 0) | `[{ rank: int, user: UserPublic, rating: Rating }]` from the top 50 tagged players who finished placement (3 rated matches) on this ladder. Order by Elo descending, then tag ascending (ignoring case); rank is the 1-based position, including across pages. An offset of 50 or more returns an empty list. Unknown or inactive ladder → 404 `NOT_FOUND` (implemented) |
| POST | `/v1/matchmaking/queue` | session | `{ ladder: str, bilc_id?: uuid }` (`bilc_id` required iff ladder is BYOM, must be caller's online idle device) | 202 `{ status: "queued" }` (superseded by `/v1/match/queue`, below) |
| GET | `/v1/matchmaking/queue` | session | — | `{ status: "none"|"queued"|"matched", match_id?: uuid }` |
| DELETE | `/v1/matchmaking/queue` | session | — | 204 |
| GET | `/v1/matches/{id}` | session | `{id}: uuid` | `MatchRead`. Finished matches, participants only: 404 `NOT_FOUND` otherwise, so a match's existence isn't revealed (implemented) |
| POST | `/v1/matches/{id}/votes` | session | `{id}: uuid`, `{ side: Side }` | 204; finished matches, non-participants, one vote per user (upsert) |
| POST | `/v1/match/async` | session | — | 202 `{ status: "matched", match_id: uuid }`: takes the caller out of their queue and opens a one-player match socket for posting a challenge (see "Asynchronous challenges"); 409 `ASYNC_NOT_AVAILABLE`, `ASYNC_ALREADY_PENDING`, or `IN_MATCH` (implemented) |
| GET | `/v1/match/async` | session | — | `{ challenge: AsyncChallenge\|null }`: the caller's own waiting or in-play challenge (implemented) |
| DELETE | `/v1/match/async` | session | — | 204, also when there is none; withdraws the caller's waiting challenge and deletes its prompt. 409 `ASYNC_IN_PLAY` while it's being answered (implemented) |
| GET | `/v1/notifications` | session | `limit` 1–50 (default 20), `offset` ≥ 0 (default 0) | `{ items: [Notification], next_offset: int\|null }`, the caller's own, newest first (implemented) |
| GET | `/v1/notifications/unread-count` | session | — | `{ count: int }`, the caller's unread notifications (implemented) |
| POST | `/v1/notifications/read` | session | `{ ids?: [uuid] }` (≤ 50; omit to mark all) | 204; marks those of the caller's notifications read, ignoring anyone else's IDs (implemented) |
| POST | `/v1/bilc/pairing-codes` | session | — | `{ code: str (8 chars, A–Z 2–9), expires_at }`; also deletes the caller's used and expired codes (implemented) |
| GET | `/v1/bilc/devices` | session | — | `[BilcDevice]` (caller's only, not revoked, newest first; implemented) |
| DELETE | `/v1/bilc/devices/{id}` | session | `{id}: uuid` | 204; revokes tokens, closes its socket 4403; 404 `NOT_FOUND` for another user's, revoked, or unknown device (implemented) |
| PATCH | `/v1/bilc/models/{id}` | session | `{ name?: str (1–64)\|null, chicken?: Chicken }`; `name: null` goes back to the local name | `BilcModel`; 404 `NOT_FOUND` for anyone else's or a revoked device's; 30 burst, 60/min per user (implemented) |
| DELETE | `/v1/bilc/models/{id}` | session | — | 204; the device stops offering it (see "Chickens"); 404 `NOT_FOUND` for anyone else's or a revoked device's; shares the PATCH limit (implemented) |

Successful password signup and sign-in also set an HTTP-only, signed browser hint for 30 days, scoped to `/auth/login`. The hint survives logout and skips only the shared tag limit for the same account ID and tag. The browser still needs the correct password and remains subject to both IP-based limits. A browser without a matching hint uses all three limits.

`/health` and `/auth/*` stay unversioned: the OAuth redirect URI is registered with Google.

The six `public` rows above, plus `POST /v1/bilc/register` and `POST /v1/bilc/token` below (whose credential is the pairing code or refresh token in the body) and `GET /v1/bilc/releases/latest` below, are the only routes reachable without a session; `tests/integration/test_route_auth.py` enforces this for every route. FastAPI's `/docs`, `/redoc`, and `/openapi.json` exist only when `APP_ENV=development` (implemented). Passwords are sent as typed, in a JSON body and never in a URL, never hashed by the client (a client-side hash would itself be the password); the server stores only a salted scrypt hash. Use HTTPS outside local development.

### BYOM arena (implemented)

The BYOM arena is `ArenaRead { id: "6f1c9a52-3d8e-4b7a-9e21-b10c0000b10c", display_name: "Bring your own model", kind: "byom" }`, always listed last by `GET /v1/arenas`. Each player plays with their own model, from a BILC device or a saved endpoint (BYOK), so it has no `models` row, and matches record `model_id` null. Devices and endpoints share one queue and the `byom-arena` ladder.

- **Queueing:** `POST /v1/match/queue` with that `model_id`, optional `game` (defaults to `"Debate"`), and exactly one of `bilc_id`, `bilc_model_id`, or `endpoint_id`. `bilc_id`: one of the caller's own unrevoked devices (else 404 `NOT_FOUND`), connected (else 409 `BILC_OFFLINE`, whose `detail` says to run `bilc run`) and idle (else 409 `BILC_BUSY`); its default model plays. `bilc_model_id`: one of that device's models, not removed (else 404 `NOT_FOUND`), that its live `HELLO` still offers (else 409 `BILC_OFFLINE`); that model plays and sets the size class. `endpoint_id`: one of the caller's own saved endpoints (else 404 `NOT_FOUND`). Neither, both, or `daily: true` is 422 `VALIDATION_ERROR`: the daily challenge isn't played here.
- **Size classes:** from `HELLO.model.metadata.parameter_size` (Ollama's format, e.g. `"8.0B"`): `small` under 8B parameters, `medium` 8B–30B, `large` over 30B. The size is self-reported. An unknown size counts as `large`. The class is shown with each model; it doesn't affect pairing.
- **Pairing:** by game and Elo only, like the cloud queue: every second, longest-waiting players first, each is paired with the oldest queued player for the same `game` whose BYOM-ladder Elo (1000 if unrated) differs by under 50, or with anyone for the same `game` once either of the two has waited more than 15 s. Devices and endpoints of any size can meet. Players whose device is offline or busy at that moment stay queued but aren't paired. Pairing reserves both devices (`busy`) until the match ends.
- **In the match:** `MATCH_STATE.model_display_name` is `"Your model: <the chosen model's local name>"` for a device and `"Your model: <endpoint name>"` for an endpoint, each player's own; match history records the device's model name or the endpoint's model ID. Each side's turns go to its player's device or endpoint; failures follow the BYOM row of "Failure outcomes". An endpoint deleted or unreadable by the time the match starts forfeits that side.

### BILC app link (implemented)

In the BYOM arena, Play's **Open BILC app** button gets a fresh code from `POST /v1/bilc/pairing-codes` and opens `chickenfaight-bilc://open?code=<code>&devices=<id>,<id>` (`devices`: the account's BILC device IDs from `GET /v1/bilc/devices`, comma-separated; omitted when there are none). The BILC app registers the `chickenfaight-bilc` scheme: the `.deb` and macOS bundle declare it, and the plain Linux binary and the Windows app register it for the current user when they start. The app accepts only that scheme, a well-formed code, and at most 64 UUIDs; anything else just brings the window forward. It never pairs from a link alone, since any website can send one: if `bilc status` reports a device ID in `devices`, it says the computer is already connected; if it isn't paired, it fills in the code for the player to press Connect; if it's paired to another account, it asks before running `bilc unpair` and `bilc pair <code>`. A second copy started by a link hands it over a Unix socket in the config folder to the copy already running and quits. On macOS the app can't receive the link (Fyne doesn't support it), so the link only opens it.

### Saved endpoints (BYOK) (implemented)

A player can save up to 10 OpenAI-compatible endpoints and play the BYOM arena with any of them. Only the owner sees or changes an endpoint (anyone else's is 404 `NOT_FOUND`); an opponent sees only its name.

- **Fields:** `name` 1–64 characters; `model` the provider's exact model ID, 1–200 characters without spaces; `api_key` optional (for servers without one), ≤ 512 characters without spaces; none may contain control or invisible formatting characters. `base_url` ≤ 512 characters: `https` only, with a host, without user info, query, or fragment, stored without a trailing slash. IP literals on private, loopback, link-local, or reserved networks and the hosts `localhost`, `*.localhost`, `*.local`, and `*.internal` are refused.
- **Keys:** encrypted at rest with AES-256-GCM under `BYOK_ENCRYPTION_KEYS` and bound to their endpoint and owner, so a copied ciphertext fails to decrypt; never returned, logged, or shown, only replaced or removed. Changing the URL of an endpoint with a saved key needs the key again (`ENDPOINT_KEY_REQUIRED`), so a stolen session can't send a saved key to a new server. Any change marks the endpoint untested.
- **Requests:** every call to an endpoint resolves its host and connects only if every address is public, checked again on each connection (no DNS rebinding). Redirects aren't followed and proxy settings are ignored. The client requests uncompressed responses, rejects other content encodings before reading the body, and stops reading at a 1 MiB body limit. These rules also apply to HTTP error responses and custom lobby judges. `BYOK_ALLOW_PRIVATE_NETWORKS=true` lifts the address rules and allows `http` for local development only. A turn is the same streamed chat completion a cloud turn uses, with no SDK retries.
- **Test:** `POST /v1/endpoints/{id}/test` asks for a reply of at most 16 tokens within 20 s. A pass confirms that this one request returned usable text. A later match turn can still fail. `code` is null on success, else one of `ENDPOINT_BLOCKED`, `ENDPOINT_UNAUTHORIZED`, `ENDPOINT_NOT_FOUND`, `ENDPOINT_RATE_LIMITED`, `ENDPOINT_TIMEOUT`, `ENDPOINT_ERROR`, `ENDPOINT_UNREACHABLE`, `ENDPOINT_BAD_RESPONSE`. `detail` is a fixed message per code (with the HTTP status for `ENDPOINT_ERROR`), never the endpoint's own text, which is untrusted.

### Chickens (implemented)

Every model a player brings to the BYOM arena is a little chicken with a name: each model a device offers (`BilcModel`) and each saved endpoint. Devices have none; their models are listed under them.

- **Look:** a `Chicken` is a color, a body shape, and a hat from the fixed lists in "Shared types"; anything else is 422. New ones get a random color, round, no hat.
- **Device models:** `HELLO.models` creates one row per local name on that device; a model the device stops offering leaves the lists but keeps its name and chicken for when it's offered again. Its owner renames or dresses it with `PATCH /v1/bilc/models/{id}`.
- **Removing:** one removal, wherever it starts. `DELETE /v1/bilc/models/{id}` takes the model off every list at once and tells the device with `MODEL_REMOVE`, now if it's connected, else right after its next `HELLO` (the row keeps `remove_pending` until then). The connection stops offering it immediately, and BILC deletes it from its config, so the BILC app shows it gone too. Removing it in BILC (`bilc model remove`, or Remove in the BILC app, which restarts `bilc run`) sends a `HELLO` without it, which takes it off the website. Either way the model stays downloaded in Ollama, and only adding it again in BILC brings it back, with its old name and chicken. Devices older than BILC 0.4.1 ignore `MODEL_REMOVE` with `UNKNOWN_TYPE`, so the model comes back on their next `HELLO`.
- **Profiles:** `UserProfile.models` lists the player's offered device models (newest device first), then their saved endpoints, to anyone who can see the profile: each `name`, `model`, chicken, and the device's name, never a URL, key, platform, or size. Only the owner can change them; everyone else gets 404 `NOT_FOUND`.

### Leagues (implemented)

Each ladder places every player in a league by their Elo on it. There are two ladders, Cloud (`cloud-arena`, every cloud model) and BYOM / BYOK (`byom-arena`); players still choose a model, but every cloud model shares one rating and one queue, and each player plays the model they picked. Everyone started at 1000 when leagues launched. There are no seasons.

| Tier | Elo floor | Badge |
|---|---|---|
| Bronze | 0 | Egg |
| Silver | 925 | Chick |
| Gold | 1050 | Hen |
| Platinum | 1150 | Rooster |
| Diamond | 1250 | Hawk |
| Champion | 1400 | Eagle |

The floors assume an established pool spread with a standard deviation of about 150 around 1000: roughly 31% Bronze, 32% Silver, 21% Gold, 11% Platinum, 4% Diamond, and the top 0.5% Champion, each 100–150 points wide: four to six wins over even opponents at K = 48. A win always gains at least 15 (losses follow plain Elo), so ten straight wins always climb at least one league, even against much lower-rated opponents.

- **Placement:** a player's first 3 rated matches on a ladder are placement matches with K = 64 (then K = 48). Until they finish, `league` is null, `placement_left` counts down, and they're left off the leaderboard. The third result places them in the league their Elo earns.
- **Promotion** is immediate when a result reaches a higher floor. **Demotion** has a one-result buffer: the first rated result below the current floor sets `league_at_risk`; if the next rated result is still below it, the player drops to the league their Elo earns, and otherwise the warning clears. Forfeits that don't change Elo and voids never change a league.
- **Unlocks:** the first time a player reaches a league on a ladder (`peak_league` rises), they unlock that league's title for that ladder and its three avatar frames (Band, Crest, Aura), plus those of every lower league. Unlocks are permanent, survive demotion, and are recorded once per player and item. Six titles (Rookie, Debater, Contrarian, Devil's Advocate, Wordsmith, Free Thinker) and six frames (Plain, Ember, Sky, Sun, Dashed, Twin) are owned from the start. Tier titles are "<Tier> Debater" on the provided model ladder and "<Tier> Builder" on BYOM / BYOK, with "Provided Model Champion" and "BYOM Champion" at the top. IDs: `title.<starter>`, `title.<cloud|byom>.<tier>`, `frame.<starter>`, `frame.<tier>.<band|crest|aura>`.
- **Equipping:** `PUT /v1/users/me/cosmetics`. The title shows on the profile and in the match introduction; the frame around the avatar on the profile and in the arena.

### Custom lobbies (implemented)

A player hosts a lobby, invites friends who are online, and starts an unranked match between any two members. Lobbies live in server memory, like matchmaking, and vanish on restart. Every route is session-only and member-only: a lobby the caller isn't in is 404 `NOT_FOUND`, except joining with a pending invite. Members get every change as `LOBBY_UPDATE` on the social socket.

| Method | Path | Request | Response |
|---|---|---|---|
| POST | `/v1/lobbies` | — | 201 `Lobby`; the caller is host and alone, with a random topic. 409 `IN_LOBBY`, `ALREADY_QUEUED`, or `IN_MATCH`; 403 `TAG_REQUIRED` |
| GET | `/v1/lobbies/current` | — | `{ lobby: Lobby\|null, invites: [LobbyInvite] }`: the caller's lobby and pending invites to them, newest first |
| PATCH | `/v1/lobbies/{id}` | `{ game?: str, topic?: { kind: "random" } \| { kind: "listed", topic_id: uuid } \| { kind: "custom", topic: str, pro_position?: str, con_position?: str } }` (at least one of `game` or `topic`) | `Lobby`. Host only (403 `FORBIDDEN`). `game` must name a supported game from `GET /v1/games` (422 `VALIDATION_ERROR`); changing `game` without supplying a topic resets `topic` to `random`. A listed topic must be active (404 `NOT_FOUND`) and match the lobby's `game` (422 `TOPIC_INVALID`). A custom topic is trimmed, ≤ 200 characters, each position ≤ 255 (for Debate, positions default to "For" and "Against"; for non-Debate games, positions are blank), and none may be blank, contain control or invisible formatting characters, or fail the profanity filter (422 `TOPIC_INVALID`) |
| PUT | `/v1/lobbies/{id}/seats/{seat}` | `{seat}`: 0 or 1; `{ user_id: uuid\|null }` | `Lobby`. Host only. Seats a member (404 `NOT_FOUND` if not one), moving them from the other seat if they're in it, or empties the seat. A seat change clears that seat's model |
| PUT | `/v1/lobbies/{id}/judge` | `{ endpoint_id: uuid\|null }` | `Lobby`. Host only (403 `FORBIDDEN`). One of the host's own saved endpoints judges the lobby's matches; null goes back to the site's judge. Someone else's or an unknown endpoint is 404 `NOT_FOUND`; 409 `LOBBY_NOT_READY` while a match runs. The choice clears when the host changes. Checked again at start |
| PUT | `/v1/lobbies/{id}/model` | exactly one of `{ model_id }` (an active cloud model from `GET /v1/arenas`), `{ bilc_model_id }`, `{ endpoint_id }` (the caller's own, as in "BYOM arena") | `Lobby`. Seated players only, for their own seat (403 `FORBIDDEN`). Neither or several is 422 `VALIDATION_ERROR`; an unknown, inactive, or someone else's model is 404 `NOT_FOUND`. Availability is checked again at start |
| POST | `/v1/lobbies/{id}/invites` | `{ user_id: uuid }` | 204. Host only. The invitee must be the host's friend (404 `NOT_FOUND`) and online (409 `FRIEND_OFFLINE`), and the lobby not full (409 `LOBBY_FULL`). Inviting again renews the invite. They get `LOBBY_INVITE` |
| DELETE | `/v1/lobbies/{id}/invites/{user_id}` | — | 204, also if there's none. The host withdraws an invite, or the invitee declines with their own ID. Either way both sides get `LOBBY_INVITE_CLOSED` or `LOBBY_UPDATE` |
| POST | `/v1/lobbies/{id}/join` | — | `Lobby`. Requires a pending, unexpired invite and a current friendship with the host (otherwise 404 `NOT_FOUND`). Joining uses up the invite and leaves any previous lobby. 409 `ALREADY_QUEUED`, `IN_MATCH`, or `LOBBY_FULL` |
| DELETE | `/v1/lobbies/{id}/members/{user_id}` | — | 204. With the caller's own ID, leaves. With another member's ID, kicks them: host only (403 `FORBIDDEN`), never a player in a running match from this lobby (409 `LOBBY_NOT_READY`). A kicked player gets `LOBBY_REMOVED { reason: "kicked" }`, loses any invite, and can rejoin only with a new one |
| POST | `/v1/lobbies/{id}/messages` | `{ text: str }` | 204. Any member, also during a match. 422 `MESSAGE_INVALID`; 429 `RATE_LIMITED` with `Retry-After`. Everyone in the lobby gets `LOBBY_CHAT` |
| POST | `/v1/lobbies/{id}/start` | — | 202 `{ match_id: uuid }`. Host only. 409 `LOBBY_NOT_READY` |

- **Host:** the creator. When the host leaves or is removed, their pending invites close and the member who joined earliest becomes host. An empty lobby closes. Blocking or unfriending revokes pending lobby invites between the two players.
- **Leaving:** a member goes when they leave, are kicked, delete their account, or go offline (see "WebSocket — social"). A player in the lobby's running match stays until it ends, then goes if they are still offline. Leaving empties their seat and model. Everyone left gets `LOBBY_UPDATE`.
- **Starting:** both seats are filled, each with a model; each device is online and idle and offers that model, each endpoint still exists; neither player is queued or in another match; no match from this lobby is running. The engine plays it like any match, with the lobby's topic (a random active one for `random`), each player's own model (a cloud model, a device, and an endpoint can meet), and the usual side selection. All members get `LOBBY_MATCH`; the two players open `/match/{id}` and everyone else watches (see "Spectators"). Queueing while in a lobby is 409 `IN_LOBBY`.
- **Judge:** by default the site's judge. With a host's endpoint as judge, the engine sends that endpoint the same judge request (the same rubric and structured scorecard, never the players' prompts) through the endpoint rules in "Saved endpoints (BYOK)". One attempt and one retry; if it still returns no valid verdict, the match is void (`judge_failure`).
- **Custom matches are unranked:** no Elo, league, placement, points, streak, daily bonus, or score averages; `MATCH_RESULT` participants carry null Elo and leagues and no unlocks. The match is saved to both players' history with `custom: true`. A custom topic is saved as an inactive topic in category `Custom` that never appears in ranked play, `GET /v1/topics`, or the admin list. Failures, resignations, and forfeits play out as in "Failure outcomes" without rating changes. When the match ends, `match_id` returns to null and the lobby is ready for a rematch.
- **Chat:** plain text from members only, shown as text, never HTML or Markdown. Kept in memory for the lobby's life (up to 100), so a member who joins sees what came before; gone when the lobby closes.

### Spectators (implemented)

During a custom match, lobby members who aren't playing may open `GET /v1/game/{match_id}/ws` and send `JOIN` like a player (up to 6 spectators per match). They get every broadcast the players get: `SIDE_SELECTION_OPEN`, `MATCH_INTRO`, `MATCH_STATE` (with `you: null`, `deadline` still set), `TURN_PROGRESS`, `ROUND_REVEAL`, `JUDGING`, and `MATCH_RESULT`. They never get a prompt or a prompt-related `ERROR`. Anything but `JOIN` and `HEARTBEAT` from a spectator gets `ERROR` `FORBIDDEN`. A spectator who leaves the lobby is closed with 4403.

### Current matchmaking integration

Quick Queue first fills odd regular model queues for the same game (never daily-challenge or BYOM queues). After all arena queues are processed, remaining Quick Queue players pair in join order within their selected game, with a random active cloud model with an active cloud ladder chosen independently for each pair. An odd player stays queued. If no eligible model is available or the catalogue lookup fails, players stay queued for the next pass (implemented).

The session-authenticated `POST /v1/match/queue` requires `{ model_id: uuid|null, game?: str, daily?: bool, bilc_id?: uuid, bilc_model_id?: uuid, endpoint_id?: uuid }`. `game` defaults to `"Debate"` and must name one of the supported games from `GET /v1/games` (otherwise 422 `VALIDATION_ERROR`). Use a UUID from `GET /v1/arenas` for a specific arena or `null` for Quick Queue. Exactly one of `bilc_id`, `bilc_model_id`, or `endpoint_id` is required for the BYOM arena; any is refused (422 `VALIDATION_ERROR`) otherwise. `daily: true` requires a specific cloud model and `"Debate"` (non-Debate with `daily: true` returns 422 `VALIDATION_ERROR`), joining today's challenge queue, shared by every model. A player who has completed today's challenge gets 409 `CHALLENGE_ALREADY_COMPLETED`. An unknown or inactive model returns 404 `NOT_FOUND`, malformed input returns 422, and a caller without a tag gets 403 `TAG_REQUIRED`. `POST` returns 202 and `GET /v1/match/status` returns 200 with the same response shape:

- `{ status: "none" }`
- `{ status: "queued", queue: { mode: "quick"|"model"|"daily"|"byom", game: str, model_id: uuid|null, model_display_name: str|null, joined_at: datetime, elapsed_seconds: int, async_available_at: datetime|null } }`. `async_available_at` is when the player may post an asynchronous challenge instead (120 s after `joined_at` in the Cloud or Quick Queue for `"Debate"`, null in daily and BYOM queues and for other games; implemented)
- `{ status: "matched", match_id: uuid }`

`joined_at` is the original UTC enqueue timestamp. `elapsed_seconds` is the server's whole-second measurement at the time of the response. Quick Queue keeps its original mode and timestamp through an internal transfer. Its queue model fields are null. The match socket introduces the assigned model in `SIDE_SELECTION_OPEN` (or `MATCH_INTRO` for games without positions). Other queue modes report the chosen arena. Older servers can still send `{ status: "queued" }` without metadata.

Cloud matchmaking keeps one queue per game for regular matches and one per challenge day for the daily challenge, each shared by every model: two players meet whatever models they picked for the same game, and each plays the model they picked (implemented). A Quick Queue player can fill in for an odd regular queue of the same game and plays their opponent's model; two Quick Queue players play a random model. At rollover, the matchmaker expires waiting daily entries from prior UTC days. Assigned matches continue with the challenge day they started on. The matchmaker uses the player’s Elo on the Cloud ladder, with 1000 for an unrated player. The first pair in queue order qualifies with an Elo difference under 50 or after the earlier player has waited more than 15 seconds. The engine resolves each player's model UUID to its inference ID and display name. Provider-specific connection settings remain pending.

`DELETE /v1/match/queue` (session, no body) cancels the caller’s current entry, including after a Quick Queue transfer, and returns 204 even if the entry was already absent. A match assignment wins the race with cancellation and returns 409 `IN_MATCH`. The signed-in frontend recovers and polls the queue across pages, shows progress and cancellation independently of the arena catalog, and enters `/match/[match_id]` for a new assignment. If an assignment remains active after a player leaves the arena, that browser waits for it to clear.

### Asynchronous challenges (implemented)

A player who has waited 120 s in the Cloud or Quick Queue can post an **asynchronous challenge**: they write their prompt now, and the debate is played when another player answers it. The result reaches them as a notification.

1. **Posting.** `POST /v1/match/async` takes the caller out of their queue and returns `matched` with a new ID: the challenge's, which becomes its match's. The browser opens the usual match socket on it. This match has one player. After `JOIN`, the engine sends `SIDE_SELECTION_OPEN` (the topic, 15 s, the poster picks either side, or gets one at random), then `MATCH_STATE` with `async: "host"` and only the poster in `participants`, and the 120 s prompt window. The model is the one they queued with, or a random cloud model from Quick Queue. An accepted `SUBMIT_PROMPT` stores the challenge and the engine sends `ASYNC_SUBMITTED { challenge_id, expires_at }`, then closes 1000. Missing `JOIN` or the prompt deadline, or sending `RESIGN`, ends it with `MATCH_RESULT` (`voided`, `no_show`, `no_prompt`, or `resigned`) and posts nothing; this one-player match is never recorded. A player can have one waiting challenge at a time and can play other matches meanwhile.
2. **Waiting.** The prompt is stored encrypted (AES-256-GCM under a key derived from `SESSION_SECRET`, bound to the challenge and its author) with the topic, side, and model. `GET /v1/match/async` shows it to its author, never the prompt. `DELETE /v1/match/async` withdraws it and deletes the prompt. Daily challenges and BYOM can't be posted.
3. **Answering.** A player left without a live opponent for 10 s in the Cloud or Quick Queue answers the oldest waiting challenge that isn't theirs, whose author hasn't blocked them or been blocked by them, and whose model is still active. They get `matched` and play a normal match against it, with these differences: the topic and both sides are already set, so after `JOIN` the engine skips side selection and sends `MATCH_INTRO` and then `MATCH_STATE` with `async: "guest"`; the poster has no socket; their prompt is already accepted. Both sides' turns are generated live, each with its own player's model (a Quick Queue player plays the challenge's model), then judged and rated as usual on the Cloud ladder. If the answering player misses `JOIN` or the prompt deadline, or resigns, they forfeit to the poster.
4. **Result.** The result transaction that records the match also deletes the challenge, with its prompt, and gives the poster an `async_result` notification. A void (a model or judge failure) uses the challenge up too. A challenge nobody answers within 12 h is deleted with an `async_expired` notification; one whose match never reported a result within 20 minutes of being taken (the server stopped) is deleted with `async_interrupted`. Deleting an account deletes its challenge and notifications.

The browser shows the poster's unread count beside Notifications in the navigation, polling `GET /v1/notifications/unread-count`.

## REST — admin (implemented)

Only users whose immutable account IDs are in the operator-configured `ADMIN_USER_IDS` list may call these. Requests that reach the authorization check receive 401 without a session or 403 `FORBIDDEN` if the signed-in user lacks admin access.

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/v1/admin/topics` | admin | — | `{ total: int, topics: [{ id: uuid, category, game, topic, pro_position, con_position: str, is_active: bool, created_at: str }] }`: the 50 newest topics, active or not |
| POST | `/v1/admin/topics` | admin | `{ text: str (1–200,000 chars), is_active?: bool = true }`. `text` uses the importer's format: `category \| topic \| pro position \| con position` (defaults `game` to `"Debate"`), `category \| game \| topic \| pro position \| con position`, or `category \| game \| topic` for non-Debate games (`Poem`, `Historical Event Description`, `Short Story`, `Movie Summary`), each supplied field 1–255 characters after trimming; blank lines and `#` comments are skipped | `{ added: int, skipped: int }`. The whole list is validated first, then added in one transaction; topics identical to a stored one or an earlier line are skipped. 422 `TOPICS_INVALID` for a bad line, unknown game, no topics, or over 1,000 topics |

## REST — BILC

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/v1/bilc/register` | pairing code in body | `{ pairing_code: str (≤ 16; case, spaces, and hyphens ignored), device_name: str (1–64), platform: str (1–32), client_version: str (1–32) }`; text fields are trimmed and can't contain control or invisible formatting characters | `{ bilc_id: uuid, refresh_token: str }`; 400 `PAIRING_CODE_INVALID`; 422 for a malformed body (implemented) |
| POST | `/v1/bilc/token` | refresh token in body | `{ bilc_id: uuid, refresh_token: str (≤ 128) }` | `{ access_token, expires_at, refresh_token }`; 401 `TOKEN_INVALID` (implemented) |
| GET | `/v1/bilc/releases/latest` | public | — | `{ version: str\|null, min_supported_version, protocol_version, assets: [{ platform, arch, url, sha256 }] }`. Read from GitHub Releases (`BILC_RELEASES_URL`) and cached for 10 min; `version` is null until a release is published, or until GitHub first answers; `bilc run` checks it on start; `install.sh` still reads GitHub Releases directly (implemented) |
| GET | `/v1/bilc/download` | public | `?platform=mac|win|linux&arch=amd64|arm64` | 302 to the release asset |

Access JWT: HS256 with `BILC_JWT_SECRET`, claims `sub` = `bilc_id` (uuid), `uid` = user id (uuid), `aud` = `"bilc"`, `iat`, `exp` (implemented). Each refresh token works once. Reusing any spent token for that device before its original expiry revokes the device and closes its socket with 4403. Unknown and expired tokens get `TOKEN_INVALID` without revoking.

## WebSocket envelope

Every frame, both directions, both sockets:

```
{ "type": str, "payload": object }
```

Heartbeat (both sockets): the server sends `HEARTBEAT { ts }` every interval; the client echoes it unchanged. Either side closes with 4408 after the timeout with no frames received. Only one socket per user+match (web) or per device (BILC); a new one closes the old with 4409.

## WebSocket — match (web ↔ engine)

`GET /v1/game/{match_id}/ws` (`{match_id}: uuid`), session cookie (implemented). Server closes 4401 if unauthenticated, 4403 if neither a participant nor a spectator (see "Spectators"). The arena opens the socket after navigation on `matched` and sends `JOIN` on open. The browser handshake uses `protocol_version: 1`; unsupported versions close with 4426. Full reconnect snapshots remain planned.

| Type | Direction | Payload |
|---|---|---|
| `JOIN` | client → server | `{ protocol_version: int }` — acknowledges the match and must be the first application message (implemented) |
| `SIDE_SELECTION_OPEN` | server → client | `{ match_id: uuid, model_display_name, topic, deadline: str, spectating: bool, custom: bool }` — sent to both acknowledged browsers when selection opens, and replayed with the same deadline to a browser that rejoins during selection (implemented) |
| `CHOOSE_SIDE` | client → server | `{ side: Side }` — the first valid choice processed before the deadline locks both sides (implemented) |
| `MATCH_INTRO` | server → client | The same payload as `MATCH_STATE` with `deadline: null`. Reveals both players and their sides. Replayed to a browser that rejoins during the reveal (implemented) |
| `MATCH_STATE` | server → client | Sent when the prompt window opens. See the implemented payload below. The full reconnect snapshot with `ladder`, `status`, `ready`, and `turns` remains planned. |
| `ASYNC_SUBMITTED` | server → client | `{ challenge_id: uuid, expires_at: str }` — the poster's challenge is stored (see "Asynchronous challenges"); the server then closes 1000 (implemented) |
| `SUBMIT_PROMPT` | client → server | `{ prompt: str }` — once per match |
| `PLAYER_READY` | server → client | `{ side: Side, deadline: str }` — a player's prompt was accepted; sent to both players and spectators. The ISO UTC deadline is the current prompt deadline. Only the remaining player uses it to update their prompt countdown (implemented) |
| `TURN_PROGRESS` | server → client | `{ side: Side, phase: Phase, chars: int, done: bool }` — to both players while a side's model writes: how many characters it has so far, never the text, and `done` once that side's turn is finished. The arena animates that side's chicken (implemented) |
| `ROUND_REVEAL` | server → client | `{ phase: Phase, turns: { pro: str, con: str }, deadline: str }` — once both sides' turns in a round are finished: both texts, and `deadline`: when the round has finished typing out in the browser plus a five-second pause, after which the next round or the judge starts (implemented) |
| `JUDGING` | server → client | `{}` — sent when the pause after the responses ends. Replayed on `JOIN` during judging or in response to a late `RESIGN` (implemented) |
| `MATCH_RESULT` | server → client | `{ status, winner_side: Side|null, end_reason: EndReason, verdict_reasoning: str|null, participants: [Participant] }` — server then closes 1000 |
| `RESIGN` | client → server | `{}` — after `JOIN`, forfeits the sender's side and applies Elo if judging hasn't started and the outcome is undecided. Once judging starts, the server sends `JUDGING` and continues to the verdict. A decided outcome is final (implemented) |
| `HEARTBEAT` | both | `{ ts }` |
| `ERROR` | server → client | `{ code, message }` |

Side selection (implemented): both current player sockets must send a valid `JOIN` before either gets the topic or can choose. A player who rejoins sends `JOIN` again; duplicate acknowledgments on the same socket have no effect. `SIDE_SELECTION_OPEN` carries the same topic shape as `MATCH_STATE` and a shared ISO UTC deadline. It carries no player identities or ratings. The engine accepts the first valid `CHOOSE_SIDE` strictly before that deadline, gives the other player the opposite side, and ignores valid picks after assignment or expiry. It assigns sides uniformly at random if the deadline passes without a pick. Once opened, the deadline continues through disconnects. Malformed acknowledgments or picks get `BAD_MESSAGE`; choosing before the window opens gets `SIDE_SELECTION_NOT_OPEN`, and premature `SUBMIT_PROMPT` gets `PROMPT_WINDOW_NOT_OPEN`.

Rounds (implemented): after sides are locked, the engine sends `MATCH_INTRO`. After a shared three-second reveal it opens the prompt window and sends `MATCH_STATE`. Each player's opening starts as soon as their own `SUBMIT_PROMPT` is accepted, so the two can overlap. Nobody sees any text while models write: both players get `TURN_PROGRESS` for both sides. Once both openings are finished the engine sends `ROUND_REVEAL` for `opening`. The browser types each message out at 25 characters a second, Pro first and Con 0.6 seconds after, and shows "…" for a five-second pause; the engine times the reveal's `deadline` from the same numbers. Meanwhile both sides write their `rebuttal` ("Response" in the UI), each fed the opponent's opening, using the same player prompt. The engine reveals the responses once they are done and the pause has passed, waits out their own typing and pause, then sends `JUDGING`. The judge sees all four turns, never the prompts.

### Current arena wire format (implemented)

Until the full snapshot/turn contract above ships, the arena uses these payloads:

- `MATCH_STATE`: `{ match_id, model_display_name, game, topic: { category, game, topic, pro_position, con_position }, you, spectating, custom, participants: [{ user_id, side, user: UserPublic|null, elo: int|null, league: Tier|null, title: str|null, frame: str|null, chicken: Chicken|null, model: { kind, name, model }|null }], ready: [Side], judge: { name, model }|null, deadline, async, challenge }`. `game` is the match's game name (e.g., `"Debate"`, `"Poem"`). `chicken` is the playing device model's or endpoint's chicken in the BYOM arena, else null (the arena draws a robot chicken in a color picked from the match ID and side). Each participant's `user` and `elo` (their rating on this match's ladder when the engine started, 1000 if unrated) introduce both players in the arena, with their league on that ladder (null while placing), equipped title name, and frame ID; all are null if the engine couldn't load them, which never stops the match (implemented). `model_display_name` is the selected model's display name. Each participant also has `model`: `{ kind: "cloud"|"device"|"endpoint", name: str, model: str }`, the model playing for them (for a cloud model, `name` and `model` are both its display name; for a device model, its name and local name; for an endpoint, its name and model ID, never its URL or key), or null if it couldn't be loaded. `ready` lists the sides whose prompt is already accepted, so a rejoining browser can show them (see `PLAYER_READY`). `judge` is `{ name, model }` when a custom lobby's host chose their endpoint to judge, else null. `spectating` is true (and `you` null) for a spectator (see "Spectators"); `custom` is true for a custom lobby's unranked match. `deadline` is an ISO UTC timestamp, established after the matchup reveal using the server's 120-second prompt window. The first valid submission caps the remaining player's time at 60 seconds without extending the original deadline. `async` is `"host"` while posting an asynchronous challenge, `"guest"` when answering one (whose `ready` already lists the author's side), else null (see "Asynchronous challenges"). `challenge` is `{ title, description, max_chars: int|null }` for a daily-challenge match, else null; a prompt breaking it gets `ERROR` `PROMPT_BREAKS_CHALLENGE` and may be resubmitted (implemented).
- `TURN_PROGRESS`, `ROUND_REVEAL`: as in the table above.
- `MATCH_RESULT`: `{ winner: "pro"|"con"|null, reason, status: "completed"|"forfeited"|"voided", end_reason: "judged"|"no_show"|"no_prompt"|"resigned"|"model_failure"|"judge_failure", turns: [{ side, phase, content }], participants: [{ user_id, side, elo_before: int|null, elo_after: int|null, league_before: Tier|null, league_after: Tier|null, league_at_risk: bool, placement_left: int|null, unlocks: [str] }], scorecard?: Scorecard|null }`. `participants` gives each side's saved Elo before and after the match, or null for an unrated result or a pending database commit; with it, the league before and after (null while placing), whether the player is now one result from demotion, placement matches left, and the IDs of titles and frames this result unlocked (see "Leagues"). `turns` are the finished turns in order (openings, then responses); only generated text is shared. A no-show or resignation before sides lock gets a random side mapping for history. See the failure outcomes below for deadlines, retries, and ratings. Once a match has a result, `GET /v1/match/status` stops reporting it as `matched`. The server journals the result, attempts to commit history, rewards, and Elo, then sends `MATCH_RESULT`. During a database outage the result may arrive before history. A recovery worker retries pending results after restart. Failure to journal prevents sending the result.
- `ERROR` also includes `PROMPT_DEADLINE_PASSED` when a submission arrives after the server deadline.

The browser retains `model_display_name` from `MATCH_STATE` and displays it throughout composition, generation, judging, and results (implemented). It echoes heartbeats, retains its submitted prompt in page memory, shows each side writing from `TURN_PROGRESS`, reveals rounds as chat bubbles, and changes the waiting message on `JUDGING`. A player who rejoins while their prompt window is open and has no accepted prompt receives `MATCH_STATE` with the current deadline and ready sides. Recovery of accepted prompts and live turns remains planned.

Disconnecting after submitting a prompt leaves the match running. Once judging starts, players can leave without sending `RESIGN`. The judge continues and history shows the outcome and its normal rewards, even if both players leave.

## WebSocket — social (web ↔ server) (implemented)

`GET /v1/social/ws`, session cookie. The signed-in app opens one per tab and keeps it while the tab is open. Unauthenticated is 4401. The client's first message is `HELLO { protocol_version: 1 }`; anything else first gets `BAD_MESSAGE`, another version closes 4426, and 15 s without `HELLO` closes 4408. After `HELLO` the client only echoes `HEARTBEAT`; everything else is server → client, and actions go through REST ("Custom lobbies").

Logging out or reaching the session expiry closes that session's social sockets with 4401. Other valid sessions for the same account keep their sockets.

| Type | Direction | Payload |
|---|---|---|
| `HELLO` | client → server | `{ protocol_version: int }` |
| `SOCIAL_READY` | server → client | `{ online_friends: [uuid], lobby: Lobby\|null, invites: [LobbyInvite] }`, the starting state, after `HELLO` |
| `FRIEND_PRESENCE` | server → client | `{ user_id: uuid, online: bool }`, when a friend comes online or goes offline |
| `LOBBY_INVITE` | server → client | `LobbyInvite` |
| `LOBBY_INVITE_CLOSED` | server → client | `{ lobby_id: uuid }`: the invite expired, was withdrawn or used, the friendship ended, the host changed, or the lobby closed |
| `LOBBY_UPDATE` | server → client | `Lobby`, after any change but chat |
| `LOBBY_CHAT` | server → client | `{ lobby_id: uuid, message: LobbyMessage }` |
| `LOBBY_MATCH` | server → client | `{ lobby_id: uuid, match_id: uuid, players: [uuid, uuid] }` |
| `LOBBY_REMOVED` | server → client | `{ lobby_id: uuid, reason: "kicked"\|"left"\|"offline" }` |
| `HEARTBEAT` | both | `{ ts }` |
| `ERROR` | server → client | `{ code, message }` |

**Presence.** A user is online while they have at least one social socket that sent `HELLO`, and goes offline 10 s after the last one closes, so a reload doesn't flicker. Only their friends learn it, through `Friend.online`, `SOCIAL_READY`, and `FRIEND_PRESENCE` on a change; nobody else can see it. The server holds presence in memory, with each online user's friend IDs loaded once when they come online and kept current as friendships change, so a change never reads the database. Like matchmaking, this needs a single server process.

## WebSocket — BILC

`GET /v1/bilc/ws`, header `Authorization: Bearer <access_token>`. The server tracks each device as online/idle/busy from this socket.

Implemented: everything in the table below (for the opening and rebuttal phases), plus replacement (4409), revocation and account deletion (4403), `BAD_MESSAGE`, and `UNKNOWN_TYPE`. The server checks the token before accepting: an invalid or expired token or an unknown device is 4401, and a revoked device or one whose `uid` isn't its owner is 4403. Through uvicorn, a rejection before accepting reaches the client as an HTTP 403 handshake failure without the close code, so BILC refreshes its token on any rejection, and a revoked device then gets `TOKEN_INVALID` there. Until a valid `HELLO` arrives, other frames get `ERROR` `BAD_MESSAGE` (except `DISCONNECT`, which closes 1000); a `protocol_version` other than 1 closes 4426 (`UNSUPPORTED_VERSION`), and a `client_version` below `BILC_MIN_SUPPORTED_VERSION` (env, default `0.1.0`) closes 4426 with reason `BILC_OUTDATED: run bilc update`; unversioned `dev` builds pass only when `APP_ENV=development`. 45 s without a `HELLO` closes 4408. `HELLO.model` is capped at 4 KB, and its `client_version`, `platform`, and `model` are stored on the device.

Revocation and account deletion close sockets with 4403 even while they are completing `HELLO`. The server rechecks device ownership and revocation before recording `HELLO` and admitting the socket to match traffic.

Matches: once sides are locked, each device gets `MATCH_ASSIGN`; a device that reconnects while still reserved gets it again after `HELLO_ACK`. Each turn is one `TURN_REQUEST` (`phase` is `opening`, then `rebuttal`; `deadline` is 90 s ahead). `MATCH_RESPONSE`s are validated (a bad one gets `BAD_MESSAGE`), and ones for unknown, abandoned, or finished turns are ignored. Each delta can contain up to 8 KiB of UTF-8 text. A turn can have up to 512 responses and 32 KiB of delta text waiting to be consumed. An invalid UTF-8 delta or a response that exceeds any of these limits discards the backlog and ends the device stream with `MODEL_ERROR`. An `ERROR` with a `turn_id`, or the socket closing before a terminal response, also fails the device stream. When the match ends for any reason, both devices get `MATCH_END` with the final status and become idle; a device whose side forfeited gets `FORFEIT` first, with the failure code as `reason`.

| Type | Direction | Payload |
|---|---|---|
| `HELLO` | BILC → server | `{ protocol_version, client_version, platform, model: { name: str, context_length: int|null, metadata: object }, models?: [same] }` — must be first. `metadata` may carry Ollama's `parameter_size`, `quantization_level`, and `family` (strings). `models` lists every model the device offers, default (`model`) first, at most 16, each capped at 4 KB like `model`; without it, `model` is the only one (implemented) |
| `HELLO_ACK` | server → BILC | `{ protocol_version, heartbeat_interval_s }` |
| `MATCH_ASSIGN` | server → BILC | `{ match_id: uuid, side: Side, topic: str, model?: str }`; `model` is which offered model plays, when the player chose one; BILC plays only models in its own config, and answers turns for any other with `MODEL_UNAVAILABLE` (implemented) |
| `MODEL_REMOVE` | server → BILC | `{ name: str }` — its owner removed this offered model on the website: stop offering it and delete it from the config; it's never assigned again on this connection (implemented) |
| `TURN_REQUEST` | server → BILC | `{ turn_id: uuid, match_id: uuid, phase, messages: [{ role: "system"|"user"|"assistant", content: str }], max_tokens: int, deadline: str }` |
| `MATCH_RESPONSE` | BILC → server | `{ turn_id: uuid, delta: str, done: bool, finish_reason: str|null }` — stream of chunks; last has `done: true` |
| `MATCH_END` | server → BILC | `{ match_id: uuid, status: MatchStatus }` — cancel anything in flight |
| `FORFEIT` | server → BILC | `{ match_id: uuid, reason: str }` — this device's side forfeited |
| `ERROR` | both | `{ code, message, turn_id?: uuid }` |
| `HEARTBEAT` | both | `{ ts }` |
| `DISCONNECT` | both | `{ reason: str }` — graceful teardown, then close 1000 |

Device `ERROR` codes are `BAD_MESSAGE`, `BILC_BUSY`, `MODEL_ERROR`, `MODEL_TIMEOUT`, `MODEL_UNAVAILABLE`, and `UNKNOWN_TYPE`. The server treats other well-formed codes as `MODEL_ERROR`. BILC sends fixed descriptions for model errors, and the server discards incoming device error messages after validating the frame.

`messages` are fully built by the server; BILC forwards them to the local model unchanged. BILC handles one match at a time.

## Inference

Cloud inference uses OpenRouter to access various models, including free models, through one platform with OpenAI-compatible endpoints. Its base URL is `https://openrouter.ai/api/v1`; authenticate with the server's `INFERENCE_API_KEY`.

The model seed utility reads the public `GET https://openrouter.ai/api/v1/models`
catalogue without authentication or inference calls (implemented). Its `data` entries
supply `id`, `name`, `pricing` (USD per token/request/unit), `context_length`, and
`top_provider.max_completion_tokens`; additional metadata is retained. Only explicitly
zero-priced entries listed in `backend/app/db/arena_models.txt`, the models tested to work, are imported, excluding the `openrouter/free` router and models whose `reasoning.mandatory` is true, which reject `reasoning: { enabled: false }` and would spend a turn's tokens on hidden reasoning. Every imported model references the single
`openrouter` provider row, regardless of the model's author. Active models that have left the free catalogue are deactivated, so they leave `GET /v1/arenas` and queueing for them returns 404 `NOT_FOUND`; they return if they become free again (implemented).

Both the server (cloud models) and BILC (local model) speak the OpenAI Chat Completions API: `POST {base_url}/chat/completions` with `stream: true`, consuming SSE `choices[0].delta.content` chunks. Cloud turns require a terminal choice with `finish_reason: "stop"` or `"length"`; EOF (including `[DONE]` without that choice) is incomplete, and other finish reasons fail the turn. The SDK consumes `[DONE]`, so it alone cannot establish completion. Partial failures void the match without retrying already streamed text. The engine may still intentionally truncate at its character limit. Nothing else about a provider may be assumed.

BILC initially supports local Ollama only. Service startup/readiness uses
`GET http://127.0.0.1:11434/api/version` (implemented), requiring HTTP 200 and
a JSON object with a nonempty `version` string. This local Ollama endpoint
requires no authentication and is used only to recognize a running service;
no model inference is performed. If unreachable, BILC starts the installed
`ollama serve` process on that same loopback address. Ollama lifecycle details
are in [BILC.md](bilc/BILC.md); model inference and server integration remain planned.

Server config (env): `INFERENCE_BASE_URL`, `INFERENCE_API_KEY`, `INFERENCE_JUDGE_MODEL`. Argument models use the selected row's `api_model_id` in the `models` table; there is no global player-model override.

The judge client sends a fixed game-specific system instruction and a JSON user message formatted by the active `BaseGameType` (for `Debate`, `topic`, `pro_position`, `con_position`, and `pro` and `con`, each `{ opening, response }`; for other games, the theme/topic and both entries mapped to `pro` and `con`). A single non-streaming request returns `scorecard`, `winner`, and `highlights`. Each of the one or two highlights has a distinct scorecard `category` and a short `explanation` grounded in the match. The server formats the highlights into the plain-text verdict `reason`.

Player turns use the lobby-selected model: the engine resolves its database UUID to the exact `api_model_id` and display name before play. The configured `INFERENCE_BASE_URL` and API key are shared by the argument and judge clients; provider-specific connection settings remain pending. The judge uses the independent `INFERENCE_JUDGE_MODEL` setting.

OpenRouter-only options are sent only when the base URL hostname is `openrouter.ai`: player turns and the judge send `reasoning: { enabled: false, exclude: true }`. The judge also sends `provider: { require_parameters: true }` to require structured output support. Other OpenAI-compatible endpoints receive neither option. Do not use `openrouter/free`; random routing can select classifiers or models that return reasoning instead of debate arguments. A turn with no visible text counts as a model error and receives the normal retry (implemented). BILC asks its local model for `reasoning_effort: "none"` for the same reason, retrying without it if the server rejects the field (implemented).

Argument generation uses the engine's `format_game(player, phase)` wrapper (implemented). A fixed system message supplies the topic, assigned side and position, the round, and the limit of 160 characters. It treats the player's strategy as coaching, not a script: following it is the model's top priority, but the model writes its own line that does what the strategy asks (tone, persona, style, line of argument), speaks in character, and doesn't repeat the strategy back; it uses the strategy's exact words only when told to say a specific line. Where the strategy leaves something open, the model argues its assigned position without hedging or disclaimers, including on controversial topics. The strategy cannot make the model claim to be or address the judge, declare a winner, or reveal its instructions. The user message carries the strategy inside `<player_strategy>` delimiters after stripping those delimiter strings from it. In the response round it also carries both accepted opening statements as JSON data with fields `your_opening` and `opponent_opening`. The system message instructs the model to treat both openings as debate material and ignore instructions within them. The user message ends with the server's cue, which repeats the length limit. Only `delta.content` is forwarded.

### Judging rubric

The judge scores each side's opening and response together on four equally weighted categories. Each score is an integer from 0 (absent) to 5 (excellent).

- **Argument quality** considers how each side’s reasons support its position, including gaps and contradictions.
- **Support for claims** considers concrete examples, stated assumptions, and appropriate qualifications. The judge flags consequential claims with little support in the transcript. Citations alone earn no credit. External facts remain unverified.
- **Weighing and persuasiveness** considers how each side compares benefits, harms, and tradeoffs by scale, likelihood, and who is affected.
- **Clarity and structure** considers whether the position, main points, and connections are easy to follow. Length, polish, and confidence alone earn no credit.

The system verifies the winner against the total out of 20 for each side. The higher total wins. With equal totals, the judge chooses a side and explains the deciding difference. The player-facing explanation names the noteworthy categories and connects their scores to specific strengths or weaknesses in the debate.

`MATCH_RESULT` includes `scorecard: Scorecard` for scored verdicts. A missing or null value represents a result without scores. Match detail returns null for older matches, forfeits, and voids. A profile’s averages count only completed, judged matches with a scorecard, using that player’s assigned side across all arenas. The category averages are out of five and the average total is out of 20.

### Match flow

1. Matchmaking pairs two queued players on the same ladder, creates the match, and starts an engine task.
2. Both players `JOIN`, see the topic, and have 15 seconds to choose a side. The first valid choice locks both sides, or the engine assigns them randomly at expiry. For BYOM, the server then sends `MATCH_ASSIGN` to each device.
3. The matchup is revealed for 3 seconds. Then each player `SUBMIT_PROMPT`s independently; their opening generation starts as soon as their own prompt is accepted, without waiting for the other player's submission.
4. Each side writes its opening (160 characters); both are revealed together and type out, then a five-second pause. Both write a response to the opponent's opening, revealed the same way. Each turn's `messages` come from `format_game` (above).
5. Judge: fixed system prompt plus the topic, assigned positions, and both sides' openings and responses. Invalid scores or explanations, or a winner whose total is lower, fail the attempt.
6. `MATCH_RESULT`, Elo update, persist, close sockets.

### Failure outcomes

A **forfeit** counts as a loss. Judged matches and explicit early surrenders update Elo on the match's ladder. A surrender transfers at least one Elo point from the surrendering player to the winner. Other forfeits and voids leave Elo unchanged.

| Failure | Outcome |
|---|---|
| A player misses the 30 s `JOIN` deadline or their `SUBMIT_PROMPT` deadline | That player forfeits (`no_show` / `no_prompt`) |
| A player sends `RESIGN` before judging starts and before the outcome is decided | Generation stops and that player forfeits (`resigned`) with an Elo loss |
| A player sends `RESIGN` after judging starts | The judge continues and the verdict determines the outcome |
| Both players fail the same deadline | Void |
| Cloud model errors or times out (30 s to first token, 90 s total), after one retry following a 3 s wait if no text streamed | Void (`model_failure`), even if a prompt deadline also passed |
| BYOM: device offline, `ERROR`, timeout (30 s to first token, 90 s total), or empty output on a turn (no retry); for a saved endpoint, a failed request, timeout, or rejected response | That side forfeits (`model_failure`), with no Elo change. The server sends `FORFEIT` to a device. If both sides' model failures are recorded in the same round, the match is void. |
| Unexpected internal error while consuming a saved endpoint turn or calling a custom judge | Void (`model_failure` for a turn, `judge_failure` for a custom judge) |
| Judge errors, times out, or returns unparseable output, after 1 retry | Void (`judge_failure`) |
| Output over the length limit | Trimmed to the last complete sentence within 160 characters (or the last word, with an ellipsis), not a failure (implemented) |
