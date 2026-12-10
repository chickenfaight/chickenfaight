# Backend

FastAPI server: REST API, matchmaking, game engine, persistence. Contracts are in [PROTOCOL.md](../PROTOCOL.md); tests in [TESTING.md](../TESTING.md).

## Stack

Python ≥ 3.14 managed with `uv`; FastAPI; SQLAlchemy 2 async + psycopg 3; Alembic (migrations); Pydantic; Authlib (Google OIDC); `better-profanity` (tag filter); Pillow (re-encoding uploaded profile pictures); `PyJWT` (BILC access tokens); PostgreSQL. PLANNED addition: `openai` (inference client).

Use a tool's current idiomatic style: `Annotated` dependencies, `Mapped[...]`/`mapped_column`, Pydantic v2 `model_validate`, `async`/`await` everywhere. Never do blocking I/O in async code.

## Layout

```
app/
  main.py         app, middleware, router registration
  config.py       Settings from env (only place that reads env)
  api/            routers — thin: parse, call a service, return a schema; rate_limit.py (per-user limits)
  auth/           google.py, dependencies.py (session user), bilc.py (BILC access JWTs and the socket's token check)
  services/       business logic; owns transactions and authorization checks
  repositories/   SQLAlchemy queries only, one class per table/aggregate
  models/         ORM classes, one file per aggregate, all exported in __init__.py
  schemas/        Pydantic: request/response bodies, WS messages, JSONB shapes
  engine/         game engine, game types (`game_types.py`), prompt templates, verdict parsing
  inference/      ModelClient interface + OpenAI/BILC/BYOK implementations
  db/             base.py, session.py, migrate.py, migrations/ (Alembic), seed.py (topics), seed_models.py (free OpenRouter models), seed_ladders.py, seed_leagues.py (development players)
```

Dependency direction: `api → services → repositories → models`. `engine` uses `services` and `inference`; nothing imports `api`. Split `schemas/schemas.py` into per-domain files as it grows, re-exported from `schemas/__init__.py`.

Rules:
- Routers declare `response_model` (or a return type) and never return ORM objects.
- Services open transactions with `async with self.session.begin():` (see `UserService.sign_in_with_google`). Exception: on routes using `CurrentUserDependency`, loading the user already began the session's transaction, so the service ends it with `commit()`/`rollback()` instead (see `UserService.claim_tag`).
- New env vars go in `Settings` and `.env.example` together; missing required vars fail at startup.

## Auth

State the auth of every endpoint explicitly; PROTOCOL.md lists which are public.
- **Web routes / match socket:** `CurrentUserDependency`. The signed session cookie holds only a random `session_token`; `SessionService` (`app/services/auth_session.py`) looks up its SHA-256 hash in `sessions`, rejecting unknown, expired, or logged-out tokens and clearing the stale cookie. Sign-in creates a row (and deletes that user's expired ones); logout deletes it. Sessions last `SESSION_LIFETIME` (14 days), which also sets the cookie's max-age.
- **BILC routes / socket:** `register` and `token` take their credential in the body (they're on the public allowlist). The socket uses `BilcIdentityDependency` (`app/auth/bilc.py`): it decodes the access JWT (HS256, `aud=bilc`, `exp` required) before touching the database, then rejects unknown devices (4401) and revoked devices or a `uid` that isn't the owner (4403), all before `accept()`. `BilcReleases` (`app/services/bilc_releases.py`, on `app.state`) answers the public `releases/latest` route from a 10-minute cache of GitHub's answer, keeping the last answer if GitHub can't be read; the tests give it a fake fetch, so they never call GitHub. `BilcService` (`app/services/bilc.py`) owns pairing and rotation; `BilcConnections` (`app/services/bilc_connections.py`, on `app.state`) owns live sockets, and its HELLO recorder is injected so socket tests never write to `POSTGRES_URL`.
- **WebSockets:** authenticate and authorize *before* `accept()`.
- **Ownership** (own device, participant in match) is checked in services, not routers. Return 404 for other users' private resources.
- **Rate limits:** routes that read other users' data or change the friends list add `dependencies=[rate_limit(burst=..., per_minute=...)]` (`app/api/rate_limit.py`), an in-memory token bucket per signed-in user that raises `RateLimitedError` (429 `RATE_LIMITED` with `Retry-After`). Each `rate_limit(...)` call is its own bucket; reuse the returned dependency to share one across routes. Values are listed in PROTOCOL.md.
- **Passwords** (`app/auth/passwords.py`): scrypt (N=2^14, r=8, p=1) with a random 16-byte salt per user, compared with `hmac.compare_digest`. Sign-in does the same hashing work for unknown tags and Google-only accounts, and raises one `InvalidCredentialsError` for every failure, so it reveals neither which tags exist nor which accounts have passwords. Signed-out routes use `rate_limit_by_ip`. Password sign-in checks its IP and tag pair before charging the shared tag bucket. Password signup and sign-in issue a signed browser hint scoped to `/auth/login` for 30 days. A hint matching the account and tag skips the shared bucket. Password verification and both IP-based limits still apply.
- Pairing codes and refresh tokens: generate with `secrets` and store only SHA-256 hashes. The current refresh token is compared with `hmac.compare_digest`. Reuse is checked by indexed lookup of the device's unexpired spent hashes.

## Game engine (partially built)

`app/engine/` — one `GameEngine` instance per match, run as its own asyncio task started by the matchmaker. It owns the match's in-memory state, active `BaseGameType` (`app/engine/game_types.py`: `Debate`, `Poem`, `Historical Event Description`, `Short Story`, `Movie Summary`), and both player sockets, and follows the match flow and failure table in PROTOCOL.md.

**BYOM** (implemented): an engine created with `devices` (user → device ID) and `bilc` (`BilcConnections`) skips the model lookup, sends each device `MATCH_ASSIGN` once the browsers' sides are locked, and gives each BYOM player a `BilcModelClient`, which sends `TURN_REQUEST`s through `BilcConnections.turn()` and yields the device's `MATCH_RESPONSE` deltas. Device turns get the same 30 s/90 s timeouts but no retry: any failure (`DeviceTurnError`, a model error, a timeout, empty output) raises `DeviceFailure`, the side forfeits, and its device gets `FORFEIT`. `run()`'s `finally` always sends both devices `MATCH_END` and frees them. `BilcConnections` holds each device's reservation (`assignments`), separate from its socket, so a device that reconnects mid-match keeps playing and is re-sent `MATCH_ASSIGN`.

Both current browser sockets must acknowledge the match with `JOIN` within 30 seconds. One acknowledgment yields a no-show forfeit at the deadline, and zero yields a void. Both acknowledgments open a shared 15-second selection window. The selection message includes the topic and deadline while keeping player identities private. The first valid `CHOOSE_SIDE` locks both sides, or the engine assigns them randomly at expiry. An early result gets a random side mapping for history if sides are still open. Once sides are locked, the engine reveals both players and their sides for three seconds, then starts the 120-second prompt window. The first accepted prompt caps the remaining player's time at 60 seconds. The engine reschedules the pending timeout and publishes the current deadline in `PLAYER_READY`. A replacement connection closes the old one with 4409 and must acknowledge again. It receives the current setup state, including the existing selection or prompt deadline when applicable. Full reconnect snapshots remain pending.

The engine keeps one receiver and one heartbeat task per browser connection. Accepted prompts are stored separately so the receiver continues reading heartbeat replies. Heartbeats are sent every 15 seconds. The browser echoes them, and 45 seconds without incoming activity closes that socket with 4408. Both tasks stop on disconnect or engine completion. Each accepted prompt is announced to everyone in the match as `PLAYER_READY`, and `MATCH_STATE` carries the sides already in (`ready`), each player's model (`model`), and a host's judge. The engine marks each successful turn complete, and reveals a round to both players only when both of its turns are done. `RESIGN` can end an undecided match until judging starts. After the response round has typed out and paused, the engine sends `JUDGING` and runs the judge even if the browsers disconnect. Newly joined browsers and late `RESIGN` requests also get `JUDGING`. `run()` cancels and awaits generation on an accepted surrender. The first outcome is recorded by `decide()` and `MATCH_RESULT` includes every generated turn (`turns`), with private prompts kept separate. Cloud turns and the judge get one retry and PROTOCOL.md's timeouts, then void the match (`model_failure`/`judge_failure`). Since nobody sees a turn before the reveal, a failed cloud turn is always retried once, and a turn with no visible text counts as a failure. Failures are logged with the match ID, and `Matchmaker.run_match` logs crashes.

| Method | Responsibility |
|---|---|
| `wait_for_players()` / `select_sides()` | Wait for both acknowledgments, send the topic with the shared selection deadline (for games with positions; games without positions assign sides immediately), and resolve the first choice or timeout |
| `receive_messages(player, socket, activity)` | Validate `JOIN`, `CHOOSE_SIDE`, and `SUBMIT_PROMPT`. Store accepted prompts and signal generation while continuing to read heartbeat replies |
| `play_round(phase)` / `generate_turn(player, phase)` | After sides are assigned, wait for both accepted prompts, generate both sides' turns for the round in parallel, trim each to 160 characters, and `reveal(phase)` sends `ROUND_REVEAL` once the previous round's pause is over. Each reveal sets the next pause: the browser's typing time (`TYPE_CHARS_PER_SECOND`, `SPEAKER_GAP_SECONDS`) plus `PAUSE_SECONDS`. The rebuttal is written during the openings' pause, then judging follows its own |
| `format_game(player, phase)` | Build the fixed-template `messages` for a turn using `self.game_type`; the player prompt and, in the rebuttal, the opponent's opening go only inside delimiters, with delimiter strings stripped from them |
| `stream_turn(player, phase)` | Stream a turn from a `ModelClient`, sending both players `TURN_PROGRESS` character counts (never text) |
| Judge adapter | Score both finished rounds using the active `game_type` rubric and validate the scores and verdict before recording the match |
| `unlink_user(socket)` | Send `MATCH_RESULT` and close the socket |
| `report_game()` | Journals the decided result to disk before sending `MATCH_RESULT`, then commits history, rewards, and Elo via `record_match()`; marks success only after commit. Database failures retain the journal for retry; disk failures prevent acknowledgement (implemented) |

The engine never calls a provider directly. `app/inference/` exposes one `ModelClient` interface (`stream(messages, max_tokens) -> AsyncIterator[str]`) with `OpenAIModelClient` (cloud, `AsyncOpenAI` with `base_url`) and `BilcModelClient` (implemented: sends `TURN_REQUEST` to a device, yields `MATCH_RESPONSE` deltas). `BilcModelClient` depends only on the `DeviceLink` protocol (`turn()`), so tests can use a fake. Tests use a fake implementation. The cloud adapter requires a terminal `stop` or `length` finish reason; partial EOF, missing finish reasons, or other completion reasons fail the turn. `[DONE]` alone is insufficient through the SDK. Engine-imposed character truncation remains intentional.

OpenRouter is the selected cloud inference provider: it offers a single platform for accessing various models, including free models, through OpenAI-compatible endpoints. Configure `INFERENCE_BASE_URL=https://openrouter.ai/api/v1` and an OpenRouter `INFERENCE_API_KEY`; BILC continues to use the user's local OpenAI-compatible endpoint. The endpoint and judge come from env (`INFERENCE_BASE_URL`, `INFERENCE_API_KEY`, `INFERENCE_JUDGE_MODEL`); argument models come from the lobby-selected database row. There is no global player-model override. Development can use another OpenAI-compatible endpoint, but the selected database row must name a model that endpoint serves; provider-specific routing remains pending. `.env.example` has both endpoint setups. [OpenRouter's free limits](https://openrouter.ai/docs/api_reference/limits) are 20 requests/minute and 50 requests/day across free variants, rising to 1,000/day after purchasing $10 in credits. One match uses 3 to 6 requests, and tips also consume quota. `GET /api/v1/key` reports the account's `free_model_daily_requests`; its legacy `rate_limit` field is deprecated. Providers can independently return 429 under load: passing paired-turn checks is evidence of current availability, never a guarantee against concurrent rate limits. On GenAI Studio, use `mistral:latest`: most of its models queue concurrent requests, so simultaneous matches slow down and can hit the 30 s first-token timeout. Its per-key rate limit (HTTP 400, 'Rate limit exceeded') caps total throughput; failed requests get the normal retry.

Live state (matchmaking queues, running engines, connected BILC devices in `BilcConnections`) is in-memory in one server process. Running multiple processes would need a shared store; out of scope. Graceful shutdown cancels and awaits all running engines before disposing the database; unfinished matches are voided without replacing an already decided result.

## Durable result recovery

`app/services/result_outbox.py` writes decided `MatchReport`s with atomic rename,
file/directory fsync, and private directory/file permissions (0700/0600). Only
result metadata, validated scorecards, and generated arguments are journaled, never player prompts.
Entries remain until the idempotent database transaction commits; a crash between
commit and removal is safely replayed. Startup launches a worker that retries
every 5 seconds, with a 10-second timeout per database write. Backlogs drain in
finish-time order before fresh writes; missing catalog rows do not strand history.
During an outage, players can receive a verdict before history becomes available.

Production volume setup, backup/restore boundaries, and restart verification are
in [DEPLOYMENT.md](../DEPLOYMENT.md#result-journal-backups-and-recovery).

## Tags and usernames

`users.tag` is the player's permanent unique identifier, null until set (PROTOCOL.md: `PUT /v1/users/me/tag`). `users.username` is a separate, changeable display name (`PATCH /v1/users/me`): not unique, 1–32 characters after trimming, no control or invisible formatting characters, and the same profanity check (`app/services/usernames.py`). Google sign-in fills it from the Google name only when creating the account; password signup requires it. Tag rules live in `app/services/tags.py`:
- Format `[A-Za-z0-9_]{3,24}`; uniqueness ignores case (unique index `uq_users_tag_lower`) but the typed casing is kept.
- Profanity: `better-profanity` whole-word check (also split on `_`, camelCase, and letter/digit boundaries), plus a short list of severe stems matched as substrings after undoing leetspeak, because tags glue words together. Ambiguous short words stay whole-word only (`class`, `grape` pass; `Scunthorpe` is a known false positive).
- Search (`UserRepository.search`): tagged users whose lowercased tag or username contains the query (LIKE wildcards escaped) or is trigram-similar to it (`%>`, pg_trgm's word similarity ≥ 0.6). Ordered exact tag, exact username, prefix, contains, then the better word similarity, tag length, tag, and `id`, so offset pages are stable. An exact tag comes first because usernames aren't unique, so nobody can bury a player by taking their tag as a username.
- Set once: `UPDATE ... WHERE tag IS NULL` makes the write atomic, and nothing else writes the column (sign-in never touches it). Matchmaking refuses users without a tag.

The signed-in player can change or clear their private email via `PATCH /v1/users/me`. Google sign-in identifies the account by `google_sub` and seeds email only at account creation, so later sign-ins preserve edits. Password sign-in uses the permanent tag.

## Daily challenges, points, and streaks

`app/services/challenge.py` derives each UTC day's topic (a stable pick from active topics) and twist (rotating through `TWISTS`: character limits and banned or required whole words), and `check_prompt()` enforces the twist when a prompt is submitted. The matchmaker keeps one queue per challenge day, `(DAILY_QUEUE_ID, day)`, shared by every model, and the engine loads that day's topic. `record_match()` writes `matches` and `match_participants`, then, under a row lock per finishing player, adds points, advances the streak (`users.points`, `users.streak`, `users.last_played_at`), and inserts into `challenge_completions` with `ON CONFLICT DO NOTHING` to award the challenge at most once. Values are in PROTOCOL.md.

## Asynchronous challenges

Contracts in PROTOCOL.md, "Asynchronous challenges". `app/services/async_challenges.py` owns the rows: `post`, `read_own`, `withdraw`, `claim_for` (the oldest answerable challenge, locked `FOR UPDATE SKIP LOCKED` and marked `in_play`), `release`, and `sweep` (expired ones, and in-play ones older than `STALE_CLAIM` whose engine isn't running, each with a notification). Prompts are encrypted by `app/services/prompt_secrets.py` (AES-256-GCM, key derived from `SESSION_SECRET` with HKDF, bound to the challenge and author); a prompt that no longer decrypts gives its challenge up. `record_match` calls `finish_challenge` in the result transaction: the challenge (and prompt) is deleted, and its author gets an `async_result` notification, so a replayed result notifies nobody twice.

The matchmaker (`app/services/matchmaking.py`) adds `async_available_at` to queue status (`ASYNC_OFFER_AFTER`), `start_async_host()` for `POST /v1/match/async`, `match_async_guests()` each tick (the one player waiting in the Cloud and Quick Queues, after `ASYNC_GUEST_AFTER`, claims a challenge and plays it), and `sweep_async()` every `ASYNC_SWEEP_EVERY`. `app/engine/async_engine.py` holds the two engines: `AsyncHostEngine` (one player; never recorded) and `AsyncGuestEngine` (the host is pre-joined with a fixed side and an accepted prompt and has no socket or assignment, so they can play other matches meanwhile). A guest engine that crashes before any result releases its challenge. `app/services/notifications.py` lists, counts, and marks a player's own notifications.

## Match history

`record_match()` saves each player's `model_name` (the cloud model's display name, or the name their BILC device reported, read when the match starts so a device that later drops still has one) and one `turns` row per non-blank turn (each side's opening and response, with its phase), with NUL bytes removed since Postgres can't store them and model output can contain them. `record_match()` adds `elo_before` and `elo_after` in the same transaction as the rating change, and returns them (or, replaying an already recorded match, the saved ones) so the engine can put them in `MATCH_RESULT`. At start the engine also loads both players' `UserPublic` fields and ladder Elo for `MATCH_STATE` (`load_players()`); a failure there only leaves them null. A player who deleted their account mid-match is saved with a null `user_id`, so the opponent keeps their result. `MatchHistoryService` (`app/services/match_history.py`) serves the routes and owns who may read what: a history only to its owner and a match only to its participants, 404 otherwise (PROTOCOL.md). Player prompts are never stored, because the arena promises players they stay private.

## Debate tips

`app/services/tips.py` holds the coach's fixed system prompt (the game's rules, the judge's criteria, and the 6 `TIPS`) and `format_tips()`, the only path from tips text to a model. `POST /v1/tips/chat` (`app/api/tips.py`) validates the conversation, looks up the active model, closes its database session, and waits for the first delta before returning a `StreamingResponse`, so a dead model is a clean 502 instead of an empty 200. Conversations are never stored.

## Admins

Operators grant topic administration by including the verified account's immutable user ID in `ADMIN_USER_IDS` (see [DEPLOYMENT.md](../DEPLOYMENT.md#runtime-configuration-and-secrets)). An empty list grants nobody. Routes that need an admin take `AdminUserDependency` (`app/auth/dependencies.py`), which raises 403 `FORBIDDEN` for anyone else. `UserRead.is_admin` uses the same check so the frontend can show admin pages. Admin routes live in `app/api/admin.py` for uploading topics (`TopicService` in `app/services/topics.py`) and listing the newest. Uploads use the same parser as the importer below.

## Account deletion

`DELETE /v1/users/me` removes the player from any lobby and closes their social sockets, then calls `Matchmaker.remove_user()` to leave the queue or trigger an unrated forfeit until judging starts. After that, the judge continues. `UserService.delete_account()` deletes the `users` row. Every table that references users must declare `ON DELETE CASCADE` or `SET NULL`, so deletion never leaves user data behind or fails on a foreign key.

## Friends

A friendship needs both players: one sends a request (`friend_requests`), and the other accepts, declines, or ignores it. A player can have any number of friends and pending requests. Accepting deletes the request and adds two `friendships` rows, one each way, so a player's friends are found by `user_id` alone; removing a friend deletes both. Requesting someone who already asked you accepts instead, so at most one request exists per pair. `FriendRepository.lock_pair` locks both `users` rows in a fixed order (`FOR NO KEY UPDATE`, so unrelated foreign key checks aren't blocked) before any change to a pair, or two players requesting each other at once would each miss the other's uncommitted row and both stay pending. All of `FriendService`'s methods act on the caller's own relationships. No route reveals another player's friends; profiles expose only how that player relates to the caller (`is_friend`, `friend_request`, `is_blocked`, `read_blocked`). Only tagged players can send or receive requests. Sending twice, and declining or removing what doesn't exist, succeed without changing anything; accepting a request that isn't open is `NOT_FOUND`.

Blocking (`blocks`, one row per direction) hides the blocker's profile from the blocked player: `UserService.get_profile` returns `read_blocked` with only the blocker's `id` and `tag` (public through search anyway) and the caller's own `is_blocked`, so the blocked player can still block back or lift their own block. `FriendService.block` locks the pair, records the block, and deletes any friendship and requests between them; while either has blocked the other, `send_request` answers `NOT_FOUND`, the same as for a missing player. Unblocking removes only the caller's own block and restores nothing. `GET /v1/block` lists the caller's own blocks, newest first; nobody can see who blocked them. Blocking doesn't hide a player from search, leaderboards, avatars, or matchmaking. Only tagged players can be blocked; blocking and unblocking twice change nothing.

## Presence and custom lobbies

`SocialHub` (`app/services/social.py`) holds every signed-in tab's social socket in memory: at most 5 per player (a sixth closes the oldest with 4409), each with a bounded send queue (256 messages; a slow client is closed with 4408 rather than buffered). When a player connects, their friend IDs are loaded once; presence changes are then sent only to online friends, and each message is serialized once for all its recipients. A player counts as offline 10 s after their last socket closes, so reloads don't flicker. The friends and blocks routes call `friendship_changed` so presence follows new and ended friendships without a reload.

`LobbyService` (`app/services/lobbies.py`) keeps custom lobbies in memory: up to 8 members in join order, two seats, each seated player's model, the topic choice, invites (120 s), and the last 100 chat messages. Nothing about a lobby is stored, so a restart closes them all. The host is the earliest member; if they leave, the next one takes over, and the lobby closes when empty. Members going offline leave, except players in a running debate, who leave when it ends. Ranked and random lobby topics come from `TopicRepository.get_random_active()`, an equal-chance pick among active topics using Python's `secrets` (the OS's random source) rather than Postgres `random()`; `GET /v1/topics?shuffle=true` samples the same way. The routes in `app/api/lobbies.py` check ownership of each model when it's picked and again at start (`check_free`, the device's state, the endpoint and arena still active), save a typed topic as an inactive `topics` row with `is_custom`, and start the engine through the matchmaker like any other match. A player in a lobby can't queue. The host may pick one of their saved endpoints as the judge (`PUT /judge`); it clears when the host changes, its ownership is checked again at start, and the engine then judges through `endpoint_client` (a deleted endpoint uses `UnavailableJudge`, so the match voids instead of falling back to the site's judge).

Issuing or accepting a lobby invite checks the current friendship under the same player-pair lock used by blocking and unfriending. Admission also checks that the host is still the player whose friendship was verified. Ending a friendship withdraws pending invites between the two players. Changing hosts closes any outstanding invites from the previous host.

A custom match (`matches.custom`) allows any two models, cloud or own, and every member who isn't seated may watch through the match socket (`GameEngine.can_watch`, at most 6). Spectators can only send `JOIN` and `HEARTBEAT`. Results are saved to history but `record_match` stops after inserting the match: no Elo, league, points, streak, daily bonus or score averages, and arena stats skip them.

The homepage reads `/v1/users/me/arena-stats` via `app/services/arena_stats.py`: caller-only points, completed/forfeited match totals, win percentage, and the latest five W/L results across all arenas. Voids are excluded; no matches yields a null percentage. No rating tables or schema changes are needed.

## Matchmaking and Elo

The arena repository joins active `models` rows to their provider. `ArenaService.list_active()` returns each model's UUID `id`, `display_name`, `kind` defaulted to `provided`, plus optional presentation identity `provider_slug` (the database provider slug) and `model_slug` (the exact API model ID). Identity metadata lets the frontend recognize the model author without guessing from display names; it does not change inference routing. It then appends the BYOM arena, whose identity fields are null (`BYOM_ARENA`, fixed `BYOM_ARENA_ID`, in `app/services/arena.py`). `GET /v1/arenas` exposes this list to signed-in users.

Cloud matchmaking keeps one queue for regular matches (`CLOUD_KEY`) and one per daily challenge date (`DAILY_QUEUE_ID`), each shared by all models; a match passes each player's picked model to the engine as `player_models` (a Quick Queue player who filled in plays the opponent's). The queue endpoint checks that the model is active and its ladder exists. Each entry holds a user UUID, enqueue time, and Elo. A user can occupy one queue or match at a time. Each pass takes the first eligible pair in queue order. A pair qualifies if its Elo gap is under 50 or the earlier player has waited more than 15 seconds. When no pair qualifies, the queue waits for the next pass.

The per-user queue index retains the current queue key, the mode the player joined, the selected arena display name, and the original enqueue time. Queue status reads this index without a database query, so the web app can recover the queue and its elapsed time across navigation or reload. At UTC rollover the matching loop removes waiting daily entries from past days. Already assigned matches continue with their original challenge.

Quick Queue holds players who joined without selecting a model and first fills regular queues, never daily-challenge queues. When the matchmaker moves a player into a model queue, it preserves the enqueue time, uses Elo 1000, and updates the player's queue index. Cancellation removes the entry from its current queue, including after a transfer that did not produce a match. After all arena queues are processed, remaining Quick Queue players pair in join order, with an independently random active cloud model with an active cloud ladder chosen for each pair. An odd player, or all players when no eligible model is available, stays queued; catalogue lookup failures are retried on the next pass.

There are two ladders: `cloud-arena`, shared by every cloud model, and `byom-arena`, shared by devices and saved endpoints. The leagues migration created both (and reset every rating to start leagues from 1000); `provision_ladders` in `app/db/seed_ladders.py` adds either if missing and leaves existing ones alone, run by `uv run python -m app.db.seed_models` after importing models or alone with `uv run python -m app.db.seed_ladders`. Queue requests for a cloud model while the Cloud ladder is missing or inactive return 404 and log a warning naming that command. The engine resolves the model UUID at startup to get the API model ID and display name. Inference uses the configured OpenRouter base URL and API key.

- **BYOM queue** (implemented): `Matchmaker.byom_queue` holds `ByomEntry(user, device or endpoint, BYOM-ladder Elo, joined time)`, filled by `register_byom()` after the queue route checks the device or endpoint (`app/api/matchmaking.py`). An endpoint entry has no device. Each tick, `pair_byom()` (a pure function) pairs ready entries by Elo like the cloud queue: under `ELO_WINDOW` (50) apart, or anyone after `WIDEN_AFTER` (15 s); model size classes don't count; the matchmaker reserves the matched devices (endpoints need none) before starting the engine, and `run_match` frees them again if the engine crashed. The `Matchmaker` and the app share one `BilcConnections`.
- **Elo** is tracked per user and ladder. Unrated players enter the queue at 1000. Judged matches and explicit early surrenders use K = 64 for a player's first 3 rated matches on the ladder (placement) and K = 48 after, each from their own count; a win always gains at least 15 (`MIN_WIN_GAIN`), so beating a much lower-rated player still counts; and calculate both updates from the pre-match ratings. A surrender transfers at least one point. The journal preserves whether a forfeit was an explicit surrender, so database recovery uses the same rule. History, rewards, challenge completion, and both rating changes commit in one transaction. Participant user rows are locked in UUID order, serializing overlapping results and account deletion. Reports are idempotent by match ID. If either player has already been deleted, the other player keeps their history and rewards and ratings are skipped. Other forfeits and voids leave Elo unchanged.
- **Leaderboards** read the current top 50 from each active ladder, ordered by Elo. Only tagged players who finished placement on that ladder are eligible.

## Leagues and cosmetics

Rules live in `app/services/leagues.py` (pure: tiers, floors, placement, `next_league()` with the one-result demotion buffer, and the cosmetics catalogue); values are in PROTOCOL.md, "Leagues". `record_match` (`app/services/rewards.py`) applies them in the result transaction: it records each participant's `league_before` and `league_after`, updates `ratings.league`, `league_at_risk`, and `peak_league`, and, when the peak rises, inserts every unlock up to it into `user_cosmetics` with `ON CONFLICT DO NOTHING`, so a replayed result unlocks nothing twice. A replay returns the saved changes (`saved_rating_changes`). The catalogue is code, not a table: its IDs are stored, so never rename or reuse one. `app/services/cosmetics.py` lists and equips; equipping checks ownership.

In development, `uv run python -m app.db.seed_leagues [--champion TAG]` adds twelve players spread across every league on both ladders (some one result from demotion), dressed in unlocked titles and frames and friends with every existing player, and makes `TAG` (default `evil_gamer`) a Champion with everything unlocked. It refuses to run unless `APP_ENV=development`.

## Saved endpoints (BYOK)

`app/services/endpoints.py` validates and stores players' endpoints and is the only code that decrypts their keys (`config_of`, for one request or match; `load_config` for the engine). `app/services/endpoint_secrets.py` encrypts keys with AES-256-GCM under `BYOK_ENCRYPTION_KEYS` (comma-separated base64 32-byte keys: the first encrypts, all decrypt, so a new key goes first and an old one is removed once nothing uses it; a removed key makes its endpoints ask for the key again). The associated data binds each ciphertext to its endpoint and owner. `app/inference/endpoint_client.py` is the only way to call an endpoint: `PublicOnlyBackend` resolves the host and connects only to public addresses on every connection, redirects and env proxies are off, responses are capped, and the OpenAI SDK makes one attempt. Failures become fixed messages (`describe_failure`); never show or log an endpoint's response or the key. The engine plays an endpoint side through the same `ModelClient` interface as a cloud model, treating a failure like a device's: that side forfeits.

## Database schema (target)

Postgres. Constraint and index names come from the naming convention in `app/db/base.py`. UUID PKs everywhere (`Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)`, matching `users.id`), except join/junction tables whose PK is a composite of other tables' UUIDs. Every table has `created_at` (`DateTime(timezone=True)`, `server_default=func.now()`). Enumerated values are Python `StrEnum`s stored with `Enum(..., native_enum=False)` (VARCHAR + CHECK) so they can change without Postgres enum migrations.

| Table | Columns | Notes |
|---|---|---|
| `users` (implemented) | `id` UUID, `google_sub?` unique (null for password-only accounts), `password_salt?`, `password_hash?` (scrypt, hex; null for Google-only accounts), `email?`, `tag?` unique on `lower(tag)` plus a `pg_trgm` GIN index on `lower(tag)` for search, `username?` (≤ 32, not unique, with its own `pg_trgm` GIN index on `lower(username)` for search), `avatar_url?`, `updated_at` | `tag` is permanent and `username` changeable (see below) |
| `providers` (implemented) | `id` UUID, `slug` unique, `display_name`, `base_url`, `adapter`, `is_active`, `updated_at` | `adapter` uses `InferenceAdapter`, stored as VARCHAR + CHECK; currently only `openai_compatible`. Credentials and inference wiring remain in server configuration / PLANNED integration |
| `models` (implemented) | `id` UUID, `provider_id`, `api_model_id`, `display_name`, `input_cost?`, `output_cost?`, `cached_input_cost?`, `pricing_updated_at?`, `context_window?`, `max_output_tokens?`, `is_active`, `delisted_at?`, `provider_metadata` JSONB, `updated_at` | Unique `(provider_id, api_model_id)`; costs are nonnegative NUMERIC(20,10) USD per million tokens (null = unknown, zero = free); token limits are positive when set. UUID-based argument model selection is implemented; provider-specific connection settings remain PLANNED |
| `ladders` | `id` UUID, `slug` unique, `display_name`, `kind` (`cloud`/`byom`), `provider_model_id?`, `is_active`, `provider_metadata` JSONB | Two rows: `cloud-arena` and `byom-arena` |
| `ratings` (implemented) | PK(`user_id`, `ladder_id`), both FKs (`CASCADE`), `elo` = 1000, `games_played`, `wins`, `losses`, `league?`, `league_at_risk` = false, `peak_league?`, `updated_at` | Created when a completed match first updates the player’s rating on the ladder. League columns use `Tier` (VARCHAR + CHECK); null while placing |
| `user_cosmetics` (implemented) | PK(`user_id`, `cosmetic_id`), `user_id` FK (`CASCADE`), `match_id?` FK (`SET NULL`), `created_at` | Unlocked titles and frames; starters aren't stored. `users.title_id?` and `users.frame_id?` hold the equipped IDs |
| `model_endpoints` (implemented) | `id` UUID, `user_id` FK (`CASCADE`), `name`, `base_url`, `model`, `api_key_encrypted?` (bytes), `last_tested_at?`, `last_test_ok?`, `chicken_color`/`chicken_shape`/`chicken_hat`, `updated_at` | A player's saved BYOK endpoints, at most 10; the key is encrypted, see "Saved endpoints (BYOK)" |
| `avatars` (implemented) | `user_id` PK, FK to `users` with `ON DELETE CASCADE`; `image` (256×256 WebP bytes) | Uploaded pictures, kept out of `users` so loading a user never loads image bytes. `process_avatar()` (`app/services/avatars.py`, Pillow) decodes, checks format and pixel count, applies EXIF rotation, crops, and re-encodes every upload, which strips metadata and anything disguised as an image. Google sign-in only updates `avatar_url` while there's no upload |
| `sessions` (implemented) | `token_hash` PK (SHA-256 hex of the cookie token), `user_id` FK to `users` with `ON DELETE CASCADE`, `expires_at` | One row per signed-in browser |
| `friendships` (implemented) | PK(`user_id`, `friend_id`), both FKs to `users` with `ON DELETE CASCADE`, CHECK `user_id <> friend_id` | Two rows per friendship, one each way; see "Friends". Replaced the unused `friends` table |
| `blocks` (implemented) | PK(`user_id`, `blocked_id`), both FKs to `users` with `ON DELETE CASCADE`, CHECK `user_id <> blocked_id`, index on `blocked_id` | `user_id` blocked `blocked_id`; see "Friends" |
| `friend_requests` (implemented) | PK(`sender_id`, `receiver_id`), both FKs to `users` with `ON DELETE CASCADE`, CHECK `sender_id <> receiver_id` | Pending only: answering deletes the row. Its migration turned old one-way adds into requests |
| `topics` (implemented) | `id` UUID, `category`, `game` (defaults to `Debate`), `topic`, `pro_position`, `con_position`, `is_active`, `is_custom` | Text fields are limited to 255 characters; category defaults to `General`; `game` defaults to `Debate`; active by default. `is_custom` marks a topic typed in a custom lobby: saved inactive and never listed, counted or chosen |
| `matches` (results implemented) | `id` UUID (the engine's match ID), `model_id?` and `topic_id?` (`SET NULL`), `game` (defaults to `Debate`), `status`, `winner_side?`, `end_reason`, `verdict_reasoning?`, `challenge_day?` (UTC date, for daily-challenge matches), `custom` (unranked lobby match), `ended_at` | Written once per decided match. `judge_metadata` and `started_at` remain PLANNED. Player prompts are never stored here (an asynchronous challenge's lives only in `async_challenges`) |
| `match_category_scores` | PK(`match_id`, `category`), `match_id` FK (`CASCADE`), `pro_score`, `con_score` | Four rows per scored verdict, each with both sides’ integer scores from 0 to 5. Written in the result transaction and included in result recovery. Profile averages use the player’s assigned side. |
| `match_participants` (implemented, without PLANNED columns) | PK(`match_id`, `side`), `user_id?` (unique with `match_id`; `SET NULL` when the account is deleted, so the opponent's history survives without user data) | Also `model_name?` (the model this player used; older rows may have none), `elo_before?`, `elo_after?` (set when the match changed ratings), `league_before?`, `league_after?` (null while placing or unrated). `bilc_model_id?` and `endpoint_id?` (`SET NULL`) record which device model or saved endpoint played, for each model's W/L on profiles (completed and forfeited matches with a winner). `bilc_device_id?` remains PLANNED. Player prompts are deliberately not stored |
| `challenge_completions` (implemented) | PK(`user_id`, `day`), `match_id?` | Its primary key is what limits the challenge bonus to once per day, even when matches finish at the same moment |
| `async_challenges` (implemented) | `id` UUID (also the answering match's ID), `user_id` unique (`CASCADE`), `model_id?` and `topic_id?` (`SET NULL`), `side`, `prompt_encrypted` (bytes), `status` (`waiting`/`in_play`), `claimed_by?` (`SET NULL`), `claimed_at?`, `expires_at` | One waiting challenge per player; the only stored player prompt, encrypted, deleted with the row |
| `notifications` (implemented) | `id` UUID, `user_id` (`CASCADE`), `kind` (`async_result`/`async_expired`/`async_interrupted`), `match_id?` (`SET NULL`), `outcome?`, `topic?`, `read_at?` | Visible only to their owner |
| `turns` (implemented, without `usage`) | `id` UUID, `match_id` (`CASCADE`), `index` (unique with `match_id`), `side`, `phase`, `content`, `truncated` | Written with the match result, in play order. `usage` JSONB remains PLANNED |
| `votes` | PK(`match_id`, `user_id`), `side` | Community opinion; never affects Elo |
| `bilc_devices` (implemented) | `id` UUID, `user_id` (`CASCADE`), `name`, `platform`, `client_version`, `model_metadata?` JSONB, `refresh_token_hash?`, `refresh_token_expires_at?`, `last_seen_at?`, `revoked_at?` | Revoking keeps the device row and clears its current refresh credential |
| `bilc_device_models` (implemented) | `id` UUID, `device_id` FK (`CASCADE`), `local_name`, `display_name?`, `model_metadata?` JSONB, `offered`, `remove_pending`, `chicken_color`/`chicken_shape`/`chicken_hat`; unique (`device_id`, `local_name`) | One row per model a device has offered (`HELLO.models`); `offered` tracks the last `HELLO` (and is cleared at once by its owner's Remove); `remove_pending` marks a removal its offline device hasn't been told about yet (`MODEL_REMOVE` after its next `HELLO`). Chicken values are checked by the API's `Chicken` schema (`app/models/chicken.py` lists them) |
| `bilc_spent_refresh_tokens` (implemented) | PK(`device_id`, `token_hash`), `device_id` FK (`CASCADE`), `expires_at` | Tracks consumed SHA-256 hashes until their original expiry. Rotation prunes expired hashes for the device and revocation clears all its hashes. The migration keeps the previously stored hash through the current token's expiry |
| `bilc_pairing_codes` (implemented) | `code_hash` PK, `user_id` (`CASCADE`), `expires_at`, `used_at?` | Used with one `UPDATE … WHERE used_at IS NULL AND expires_at > now() RETURNING`, so a code works once even under concurrent requests |

`?` = nullable. All FKs are indexed.

### JSONB conventions

- JSONB is only for provider/model metadata and usage: data whose shape varies by provider and is never filtered or joined on. Everything else is a real column.
- Each JSONB column has a Pydantic schema in `app/schemas/`; validate before writing, parse when reading.
- Never put secrets, tokens, or player prompts in JSONB. Cap client-supplied JSON (`model_metadata`) at 4 KB.

| Column | Shape |
|---|---|
| `ladders.provider_metadata` | `{ provider: str, context_length?: int }` |
| `models.provider_metadata` | Provider-specific object, validated with `ModelProviderMetadata`; pricing and token limits use dedicated columns |
| `bilc_devices.model_metadata` | `HELLO.model` from PROTOCOL.md |
| `bilc_device_models.model_metadata` | That model's `HELLO.models[]` entry |
| `turns.usage` | `{ latency_ms: int, first_token_ms: int, prompt_tokens?: int, completion_tokens?: int, finish_reason?: str }` |
| `matches.judge_metadata` | `{ model: str, attempts: int, raw_output: str, usage: <turns.usage shape> }` |

## Changing the schema

Alembic migrations live in `app/db/migrations/versions/` (config in `pyproject.toml`). The server applies them on every startup (`app/db/migrate.py`, all in one transaction), so after `git pull` you only restart it. Never hand-run SQL against a shared schema.

**Workflow**
1. Start the server once so your local DB is current (autogenerate refuses to run against an outdated DB).
2. Edit or add the model in `app/models/` and export it from `app/models/__init__.py` (unexported models are invisible to Alembic).
3. `uv run alembic revision --autogenerate -m "<what changed>"`.
4. Read the generated file and fix what autogenerate gets wrong (list below). `downgrade()` must undo `upgrade()` exactly.
5. Restart the server (or `uv run python -m app.db.migrate`), then `uv run pytest`.
6. Commit the model change and its migration together, and update the schema table above.

**Rules**
- Never edit or delete a migration that is on `main`; add a new one. Teammates' databases already ran the old version and would silently diverge. Editing your own unmerged migration is fine; reset your local DB afterwards.
- New columns on existing tables are nullable or have a `server_default`, so existing rows survive.
- Before merging a PR, merge `main` into your branch and run `uv run pytest`.
- Autogenerate needs review for: renames (it emits drop + add, which loses data; use `op.alter_column(..., new_column_name=...)` or `op.rename_table`), changed `server_default`s, CHECK constraints from `Enum(native_enum=False)`, and data backfills (`op.execute`). It handles expression indexes such as `lower(username)`.

**Protocols** — what happens on its own, and what (if anything) you do:

| Situation | Automatic | You do |
|---|---|---|
| Someone merged a migration | Applied on your next server start | Nothing |
| You changed a model without a migration | Startup logs "Models don't match the migrations"; `test_models_match_migrations` fails | Workflow steps 3–6 |
| Your branch and `main` both added a migration ("multiple heads") | Dev server applies both; `test_migrations_have_a_single_head` fails | Whoever merges second: `uv run alembic merge heads -m "merge"`, commit the file |
| Your DB has a migration this checkout lacks (you switched branches), or predates Alembic | With `APP_ENV=development`, startup wipes and rebuilds the local DB and logs it; otherwise it refuses to start and prints the reset command | Nothing; sign in again. To keep local data, run `uv run alembic downgrade <shared revision>` before switching branches |
| A migration fails partway | The whole upgrade rolls back; the server doesn't start | Fix the migration (it isn't on `main` yet) and restart |
| Local DB is in a strange state | — | `uv run python -m app.db.migrate --reset` (development only) |
| Production | Migrations run on startup; never auto-reset (`APP_ENV` unset) | Run one server process; concurrent startups would race on migrations |

The temporary topic importer lives in `app/db/seed.py`; its parser and duplicate-skipping (`parse_topics`, `add_topics`) are in `app/services/topics.py`, shared with the admin upload route (see "Admins").
Migrations create the `topics` table; from `backend/`, run
`uv run python -m app.db.seed topics.example.txt`.
New topics are active by default; pass `--inactive` to add inactive topics. Each UTF-8 line is
`category | topic | pro position | con position` (Debate), `category | game | topic | pro position | con position`, or `category | game | topic` (non-Debate games; no embedded pipes); blank lines and `#` comments are ignored.
All supplied fields must contain 1–255 characters, and `game` (when given) must name a valid game type. The whole file is validated before writing,
and imported in one transaction. Identical category/game/topic/position entries are skipped, including duplicates
within the file; existing rows are unchanged. Run one importer at a time, since the
model has no uniqueness constraint on topic content.

The OpenRouter model importer is `uv run python -m app.db.seed_models` from `backend/`,
after migrations have run. Catalogue fetching, validation, and database writes all live in
`app/db/seed_models.py`; it reads the full public catalogue without an API key or inference requests, reports listed models that are no longer importable and other free candidates outside the allowlist, and prints the free-variant rate limits. Unlisted candidates still need game compatibility tests before being added to `arena_models.txt`. Seeding verifies pricing, not concurrent availability. Only models with explicit zero prompt and
completion prices and zero for every other supplied price are imported; missing token
prices, dynamic pricing, the `openrouter/free` router, and models whose `reasoning.mandatory` is true are excluded (they reject `reasoning: { enabled: false }`, and hidden reasoning would use up a turn's tokens). Names, exact API IDs, context/output limits,
and validated provider metadata are stored; token prices are converted from USD per
token to USD per million tokens, with a refresh timestamp. Missing cache prices remain null.
One transaction upserts a single provider (`slug=openrouter`, OpenRouter API base URL,
`adapter=openai_compatible`) and models by `(provider_id, api_model_id)`, preserving their
UUIDs and existing activation flags. New rows are active. Only models listed in `app/db/arena_models.txt` are imported: free models come and go and many can't play (rate-limited shared pools, classifiers, music generators), so a model is added only after real test turns. `GET /v1/arenas` lists arenas in the file's order (unlisted ones after, then BYOM), so the first listed model is the clients' default. Active OpenRouter models that are unlisted or no longer importable are deactivated and given `delisted_at`, and they return, with the same UUID, when a later run finds them free again; a model deactivated by hand has no `delisted_at`, so it stays off. An empty catalogue deactivates nothing, and other providers are unchanged. This only happens when the command runs; it isn't automatic availability synchronization. Model authors never get provider rows.

Code can call `await import_topics(session, path, is_active=True)` with a fresh session
and a `pathlib.Path`. `TopicRepository` provides add, ID/content lookup, and random
active-topic selection (returns `None` when none are active); callers own transactions.
