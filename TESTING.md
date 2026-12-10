# Testing

Run the backend with `uv run pytest` from `backend/`, frontend unit tests with
`pnpm test` and browser tests with `pnpm test:e2e` from `frontend/`, and BILC with
`go test -race ./...` from `bilc/` (and `go test ./...` from `bilc/app/` for the desktop app, which needs cgo and the X11/GL headers listed in BILC.md). CI is configured to run all suites. Tests use deterministic
models and local fake HTTP servers; no provider credentials or Ollama are needed.

CI runs on every pull request, push to `main`, and manual dispatch. The active
`protect-main` repository ruleset requires **Frontend checks**, **Backend tests**,
**Browser tests**, and **BILC checks**, with the branch up to date, before `main`
can be updated. Keep these check names stable. The required **Browser tests** job
passes only when all three browser jobs pass. The app release workflow
calls the same CI before publishing, so browser failures also block a release.
`Frontend checks` additionally validates the shared frontend/backend version and
backend lockfile with `.github/scripts/check-app-version.py`; on app release tags
it checks the tag too. See [DEPLOYMENT.md](DEPLOYMENT.md#releases).

## Backend (pytest)

Tooling: `pytest`, `pytest-asyncio`, `pytest-cov`, `respx` (dev dependencies; config in `pyproject.toml`, `asyncio_mode = "auto"`, session-scoped event loop). Run with `uv run pytest` from `backend/`.

```
backend/tests/
  conftest.py       fixtures: db_session, make_user, client, log_in
  unit/             pure logic/adapters — no DB or external network
  integration/      HTTP/WS endpoints against a real test database
```

Files are `test_<module>.py`, mirroring `app/`, with unique basenames across folders. Older `unittest`-style files in `tests/` still run under pytest.

**Database.** Use real Postgres, not mocks or SQLite: a separate `chickenfaight_test` database set by `TEST_POSTGRES_URL`. Its name must end in `_test` and it must differ from `POSTGRES_URL`; unsafe targets fail before any reset. Integration tests skip without a URL locally and fail in CI. Once per session the database is wiped and built by running the Alembic migrations (`app.db.migrate`), never `create_all`, so every run tests the migrations. Each test runs inside an outer transaction that is rolled back, with the session bound using `join_transaction_mode="create_savepoint"` so services' own `session.begin()`/`commit()` still work. `make_user` commits its rows so a service's rollback can't undo them.

**HTTP.** Use `httpx.AsyncClient` with `ASGITransport(app=app)` (the `client` fixture overrides `get_session` with the test session). `log_in(user)` overrides `get_current_user`; the cookie itself is tested in `test_auth_sessions.py`.

**Mocking models.** Engine tests use scripted clients (`RecordingClient`,
`ScriptedClient`) and fake device sockets, patching the engine's client lookup.
`test_judge_client.py` checks the real judge adapter's request, refusal handling, and scorecard validation, including the winner rule and ties.
`test_inference_http.py` runs the real SDK against a loopback HTTP/SSE server for
fragmentation, content-only streaming, HTTP failures, and cancellation.

**Coverage.** `uv run pytest --cov=app --cov-branch --cov-report=term-missing
--cov-report=xml` produces branch coverage and `coverage.xml` (uploaded in CI).
Review uncovered behavior rather than requiring an arbitrary global percentage.

### Required coverage

Every backend feature ships with tests for both behavior and security:

- **Every endpoint:** happy path; unauthenticated → 401; another user's resource → 404/403; invalid input → 422.
- **WebSockets:** reject unauthenticated (4401), non-participant or revoked (4403); a second connection replaces the first (4409); unknown `type` → `UNKNOWN_TYPE`. BILC rejects wrong `protocol_version` (4426); browser JOIN also rejects wrong versions with 4426.
- **Engine** (with scripted model clients): both rounds (opening, then a response to the opponent), progress without text, simultaneous reveal, and the pause that times the next reveal; one prompt per player; deadlines → forfeit; both miss → void; implemented rows of the failure table in PROTOCOL.md; judge output parsing (valid, invalid, invalid-then-retry); successful recording runs once.
- **Prompt safety:** `format_game` strips delimiter strings from player prompts; player prompts never appear in judge messages or in other users' responses; over-length output is trimmed to 160 characters (at the last sentence end) without failing the turn, including from a BYOM device that ignores `max_tokens` (`test_engine_arena.py`, `test_engine_byom.py`).
- **Ladders** (`test_ladder_seed.py`): provisioning adds the Cloud and BYOM ladders once, repeats safely, and makes queueing work for every active model; a missing Cloud ladder is a 404 with a logged warning.
- **Leagues** (`tests/unit/test_league_rules.py`, `test_leagues.py`): tier floors and boundaries; placement hides the league and uses K = 64 (then 48); a win gains at least 15; promotion is immediate; demotion needs two results in a row below the floor and a recovery clears the warning; `peak_league` never falls; reaching a league unlocks it and every lower one, per ladder for titles, once, kept after demotion; replays unlock nothing new; voids and unrated forfeits change no league; `MATCH_RESULT` and match history carry leagues and unlocks; cosmetics listing, equipping owned items, refusing unowned or wrong-kind IDs (`COSMETIC_NOT_OWNED`), and clearing; profiles show the equipped title and frame; leaderboards skip players still placing.
- **Saved endpoints (BYOK)** (`tests/unit/test_endpoint_client.py`, `test_endpoints_api.py`, `test_engine_endpoints.py`): encryption round trip, tampered and moved ciphertexts and unknown keys failing, rotation; keys never in any response; owner-only access (404 otherwise); URL rules (https only, no credentials, query, or fragment, private literals and local names refused); changing the URL needs the key; the 10-endpoint limit; `BYOK_UNAVAILABLE` without a key; the address check rejects private, loopback, link-local, mapped, and mixed DNS answers on every connection, with no redirects and a capped response; each failure maps to its fixed code without echoing the endpoint; queueing with `endpoint_id`; the engine plays an endpoint side, mixed with a device, and forfeits a missing or failing endpoint; rate limits.
- **Chickens and device models** (`test_chickens.py`): `HELLO.models` becomes one row per model, default first, and older clients' single `model` still does; a model the device stops offering leaves the list and returns with its name and chicken; renaming, resetting a name, and restyling are owner-only (404 otherwise) and validated (422 for unknown hats or invisible names); devices have no edit route; queueing with `bilc_model_id` plays that model and uses its size class, refuses a model the device no longer offers or its owner removed (409), and takes exactly one source; `MATCH_ASSIGN` names the model only when one was chosen; removing a model takes it off every list and sends its connected device `MODEL_REMOVE` (an offline one gets it after its next `HELLO`, and a later `HELLO` that offers it again brings it back with its name and chicken), and only its owner can (`test_bilc_socket.py` checks the message after `HELLO_ACK`); BILC stops playing a removed model and deletes it from its config (`handler_test.go`, `config_test.go`); profiles list device models, then endpoints, with no URLs or platforms, each with its W/L (voids count as neither); restyling an endpoint keeps its test result.
- **Asynchronous challenges** (`test_engine_async.py`, `tests/integration/test_async_challenges.py`, `tests/unit/test_prompt_secrets.py`, browser `async-challenge.spec.ts`): the host engine posts a side and prompt and sends `ASYNC_SUBMITTED`, and posts nothing on a missed deadline, a resignation, or an existing challenge; the guest engine skips side selection, plays the author's prompt on their side only, never shows it to the guest or judge, and forfeits a guest who misses `JOIN` or the prompt deadline; prompts are stored encrypted and bound to their row; claiming takes the oldest answerable challenge, skipping the player's own, blocks either way, inactive models, expired and in-play ones; withdraw, release, and the sweep (expiry, interrupted, running engines kept); recording deletes the challenge and notifies its author once with their outcome; posting needs 120 s in the Cloud or Quick Queue and one challenge at a time; a lone queued player answers one and the author holds no assignment; notifications are private, counted, and marked read. The e2e server shortens the waits (5 s to post, 1 s to answer).
- **Elo and matchmaking:** Elo math against hand-computed values; per-ladder isolation; queue pairing window; rated early surrender, including the minimum Elo loss and journal replay; unrated forfeits and voids. Quick Queue fallback pairs remaining players in order after arena matching, chooses a random playable cloud model per pair, retains odd players, and safely waits on an empty catalogue or lookup failure. Catalogue lookup filters inactive models and missing/inactive cloud ladders. An odd leftover pairs with a later arrival; cancellation during catalogue lookup can leave fewer than two players safely. `test_quick_queue_flow.py` connects HTTP queueing and polling to the real test-database catalogue and engine task startup/cleanup, stubbing match execution. Quick Queue cancellation allows rejoining without duplicate entries and removes the correct entry even after transfer to a model queue.
- **Migrations** (`test_migrations.py`, `test_migration_history.py`, already written): one head; models match migrations; full downgrade/upgrade round trip; startup keeps data on a current DB, resets only unrecoverable DBs and only when allowed; drift warning. New migrations need no new tests unless they move data.
- **User tags:** format and profanity rules (including innocent words that contain short profanity); taken ignoring case; set once, never changed (including by sign-in); matchmaking refuses users without a tag. **Usernames:** change any number of times without touching the tag; not unique; blank, over-long, control or invisible characters, and profanity rejected; Google sign-in starts them from the Google name.
- **OpenRouter model importer:** catalogue HTTP errors and validation; only models in `arena_models.txt` are kept; the seed command recreates the committed list and ladders from an empty test database, reports unlisted candidates, and preserves UUIDs on rerun; explicit zero pricing (including extra charges, unknown and dynamic prices); models with `reasoning.mandatory` are skipped, and delisted if they start requiring it; one OpenRouter provider across model authors; deduplication and repeat imports preserve UUIDs and activation flags; refresh updates limits/metadata; unrelated rows remain unchanged; models leaving the free list, or going paid, are deactivated and leave the arena list and queue; they return with the same UUID when free again; hand-deactivated models stay off; an empty catalogue deactivates nothing.
- **Homepage arena stats** (`test_arena_stats.py`): caller-only totals and points, authentication, no-match defaults, completed and forfeited wins/losses, void exclusion, and newest-first recent form capped at five.
- **Leaderboards** (`test_leaderboards.py`): session auth and rate limit, the Cloud and BYOM ladders, per-ladder Elo and eligibility (placement finished), stable ties across pages, the top-50 cap, and public player fields only.
- **Profiles and search:** responses carry only `UserPublic`/`UserProfile` fields (never email); unknown tag → 404 `NOT_FOUND`; ranking order across tags and usernames, with an exact tag first; typo tolerance on both; LIKE wildcards in the query match literally; pagination and `next_offset`; blank query → no items.
- **Password auth** (`test_password_auth.py`): signup signs in; only a salted hash is stored; taken tags (ignoring case) and invalid tags are rejected; malformed bodies, including a client-sent `password_hash`, get 422; wrong password, unknown tag, and Google-only account get the identical 401; signup and login are rate-limited per IP. Login tests also verify that the shared tag limit applies across IPs and tag case variants for unrecognized browsers, and that a matching returning-browser hint still requires the correct password.
- **Route auth** (`test_route_auth.py`): every HTTP route in the OpenAPI schema returns 401 without a session unless it's on the public allowlist, so a new route can't ship public by accident; API docs follow `APP_ENV`; CORS allows only the frontend; the match socket rejects no session (4401), a foreign or missing Origin (4403), and players not in the match (4403). Socket tests use `TestClient(app)` without `with`, because startup would migrate the real database.
- **Match history** (`test_match_history.py`, `test_match_ratings.py`, engine tests): saved models, arguments, and Elo; win, loss, and void for each outcome; newest-first paging; owner-only lists and participant-only details return 404 otherwise; prompts are never returned; deleted players, topics, and models; a player deleted mid-match; the result is durably journaled before players are told; the migration backfills cloud model names. `MATCH_STATE` introduces both players (public fields only) with their Elo on this ladder, 1000 when unrated, and still starts when they can't be loaded; `MATCH_RESULT` reports each side's Elo before and after, null when ratings didn't change; replaying a recorded result returns the saved changes (`test_match_ratings.py`).
- **Daily challenges and rewards** (`test_challenge.py`, `test_rewards.py`, `test_challenge_api.py`, engine tests): twists rotate by day and check limits and whole words; points for judged, forfeited, and voided matches; streaks count new days only, reset after 48 h, read as 0 after lapsing, and pay a 7th-day bonus; the challenge pays once per day and only on its own day; deleted players leave their opponent's history; rank ties; `/v1/challenge/today`; completed players can't requeue; the daily queue is separate; the engine enforces and announces the twist, uses the day's topic, and records once. An autouse fixture stubs `report_game` so engine tests never write through the real `SessionFactory`; opt out with `@pytest.mark.records_matches`.
- **Tips chat** (`test_tips.py`, with a fake model client): streams from the chosen model; the system prompt comes first and contains every tip; player text can't add a system turn; malformed, non-alternating, and oversized conversations are rejected before any model call; inactive models get 404; failure before replying is 502, failure mid-reply ends with a note; rate limit.
- **Profile pictures** (`test_avatars.py`, `test_avatars_api.py`): accepted formats become 256×256 WebP; EXIF including GPS is stripped; rotation is applied; transparency kept; non-images, disguised SVG/script, GIF, truncated files, oversized uploads, and huge pixel counts are rejected without storing anything; uploads get a new versioned URL; removal; Google sign-in keeps an uploaded picture; auth required.
- **Account deletion** (`test_account_deletion.py`): deletes the user and every session; the user disappears from friends lists (both directions), profiles, and search; leaves the queue; forfeits a live match; requires auth.
- **Admin topics** (`test_admin_topics.py`, `test_admins.py`): `ADMIN_USER_IDS` accepts UUIDs, rejects malformed entries, and grants nobody when empty. Ungranted accounts get 403 `FORBIDDEN` on every admin route and write nothing, including when they hold a former administrator tag. `/auth/me` reports the same grant. Uploads add new topics, skip duplicates, and can add inactive ones. Invalid lists return 422 `TOPICS_INVALID` and add nothing. Malformed bodies return 422 for granted accounts.
- **Sessions** (`test_auth_sessions.py`): Google sign-in starts a session that `/auth/me` accepts; only the token's hash is stored; missing, unknown, malformed, forged, and expired tokens and deleted users get 401; logout revokes the token so a copied cookie fails, and only ends that one session; sign-in clears that user's expired sessions.
- **Friends** (`test_friends.py`, `test_migrations.py`): a request makes no friendship until accepted; sending is idempotent; requesting someone who asked you, or a friend; only the receiver can accept; declining and withdrawing, and asking again; many friends and requests at once, and shared friends; removing ends it for both and leaves other friendships; outsiders can't touch a request; self → 422 `FRIEND_SELF`; unknown or untagged player → 404; a sender without a tag → 403; responses carry only `UserPublic` fields; deleted users leave friends and requests; `is_friend` and `friend_request` reflect the caller only; rate limits. Two players requesting each other at once, on separate connections, become friends with nothing left pending (it fails without `lock_pair`). The migration turns one-way adds into requests, keeps mutual ones, and restores both on downgrade.
- **Blocks** (`test_blocks.py`): the blocked player gets `read_blocked` with only the blocker's ID and tag; the blocker sees `is_blocked`; unblocking restores the profile and leaves the other player's block, which the player can still see and lift from the blocked profile; blocking and unblocking are idempotent; blocking ends friendships and requests both ways; neither player can send a request (404); self → 422 `BLOCK_SELF`; unknown or untagged player → 404; deleted users leave no blocks; the blocked list shows only the caller's own blocks, newest first, with only `UserPublic` fields, pages with `next_offset`, and drops unblocked players; rate limits.
- **Presence** (`tests/unit/test_social.py`, `test_social_socket.py`): `HELLO` first and a wrong version closes 4426; only friends hear presence; a reload inside the 10 s grace sends nothing; a sixth tab closes the oldest (4409); a client that falls behind is closed (4408); new friends learn each other's presence.
- **Custom lobbies** (`tests/unit/test_social.py`, `test_custom_lobbies.py`, `test_engine_custom.py`): one lobby per player and no queueing from it; invites only to online friends, with room, and they expire; only the host changes the lobby or removes members, and the next member becomes host; chat is capped, kept for newcomers and rate limited; typed topics are checked and never listed; shuffled topic lists are fresh random samples of distinct active topics, and a random topic can be any active one but never an inactive one; seated players pick their own models, ownership is checked, and the host starts; players in a running match can't be removed and stay while offline; a device can face a cloud model; only lobby members who aren't playing may watch, and a spectator who leaves is closed; a custom result is saved without changing Elo, points or stats; only the host picks a judge, from their own endpoints, it clears when the host changes and is checked again at start; the host's endpoint judges, and its failure or deletion voids the match instead of using the site's judge; every accepted prompt sends `PLAYER_READY`, and `MATCH_STATE` names each side's model.
- **Rate limits:** `TokenBucket` unit tests with a fake clock (burst, refill, cap, rejected requests cost nothing, per-key isolation, pruning); per route, request burst + 1 gets 429 `RATE_LIMITED` with `Retry-After`. An autouse fixture resets limits between tests.
- **BILC auth** (`test_bilc.py`): pairing codes are single-use and expire, and accept lowercase and hyphens; refresh tokens rotate and expire after 30 days unused; reusing an unexpired spent refresh token revokes the device and closes its socket even after multiple rotations. Wrong, expired, and other devices' tokens are rejected without revoking. Revoked devices are rejected; only hashes are stored; device info is validated; device lists and revocation act only on the caller's devices; account deletion removes devices; rate limits. The socket's token check (`get_bilc_identity`, called directly with the test database patched in) rejects missing, forged, expired, wrong-audience, `alg: none`, and incomplete tokens (4401), unknown devices (4401), and revoked or wrongly owned devices (4403).
- **BYOM** (`test_bilc_rules.py`, `test_bilc_turns.py`, `test_engine_byom.py`, `test_byom_queue.py`, `test_matchmaking.py`): size classes and their boundaries, unknown sizes, and version checks (dev builds only in development); `tests/fake_bilc.py`, a fake BILC device on an in-memory socket run by the real `BilcConnections`, covers status and reservations, `MATCH_ASSIGN`/`FORFEIT`/`MATCH_END`, re-sending the assignment after a reconnect, turns streaming in order with the right `TURN_REQUEST`, device errors, disconnects mid-turn, offline devices, ignored unknown or abandoned turns, malformed responses, and 4426 for outdated clients. The real engine with two fake devices covers: each turn goes to its own player's device with only that player's strategy, both rounds (the rebuttal sees the opponent's opening), progress and the reveal, judging, and `MATCH_END` with devices idle afterwards; a device error, a silent device (timeout), empty output, and an offline device each forfeit that side only, without judging; and resigning mid-turn ends both devices' turns. Pairing: by Elo only, close ratings at once, anyone after 15 s, a close rating found past a distant one, longest-waiting first, reservations, offline devices waiting, cancel. Queue route: offline/busy/foreign devices, missing `bilc_id`, `daily`, `bilc_id` on a cloud arena, tags.
- **BILC releases** (`test_bilc_releases.py`, GitHub faked with `respx` or a fake fetch): the public route's shape, no release yet, its rate limit; reading the version, assets, and checksums; nothing published; another component's tag; the 10-minute cache; failures keeping the last answer without an immediate retry.
- **BILC socket** (`test_bilc_socket.py`, `TestClient` with the identity overridden and a fake HELLO recorder): `HELLO` first, `HELLO_ACK`, bad frames and invalid or oversized `HELLO` get `BAD_MESSAGE` without closing, 4426 for another protocol version, `UNKNOWN_TYPE`, `DISCONNECT`, replacement (4409), heartbeats, and 4408 on silence or no `HELLO`.

### Launch regression coverage

- `test_launch_regressions.py`: Quick Queue never enters daily queues regardless of
  insertion order; same-day matches after streak bonuses on days 7/14; exact 48-hour
  boundary; neither/one player joins and departure before the opponent arrives;
  socket replacement prevents old-reader actions; malformed JSON/binary frames,
  prompt boundaries and resubmission; cancelling real engines during join,
  generation, or judging awaits workers; matchmaker shutdown; stale engine cleanup
  preserves a newer assignment; failed recording retries and concurrent reporting.
- `test_engine_side_selection.py`: two browser acknowledgments before the topic,
  first valid pick across both sockets, a matchup reveal before the prompt timer,
  expiry and late picks, reconnects with
  the original deadline, stalled sends, surrender before assignment or during the other player's pending turn, and the cutoff before the response round is revealed. A late `RESIGN` or a reconnect receives `JUDGING`, and the judge can finish after the browser leaves.
- `test_result_atomicity.py`: failures during either rating update roll back history,
  turns, rewards, challenge completions, and both ratings; retry and replay are safe;
  NUL output is sanitized; a deleted participant does not prevent opponent history.
- `test_result_outbox.py`, `test_result_recovery.py`, and
  `test_engine_journal_cleanup.py`: abrupt subprocess exit/reopen, ordered backlog
  and background retry after DB outages, bounded writes, commit-before-unlink
  replay without duplicate rewards/Elo, deleted catalog rows, private/allowlisted
  journal data, corrupt entries, and disk-write failure preventing acknowledgement
  while still cleaning up cloud/BILC resources. All use temporary journal paths.
- `test_concurrent_writes.py`: independent committed DB connections compete for a
  pairing code, refresh token, case-insensitive signup, block/accept, and overlapping
  match reports. Rewards/ratings are not lost and daily bonuses remain once per day.
- `test_database_safety.py`: destructive test utilities reject unsafe database URLs.
  `test_production_config.py`: a fresh process verifies secure/HTTP-only/SameSite
  cookies, expiry, production docs disabled, and allowed/rejected CORS preflights,
  without invoking production lifespan or touching a database.

## Frontend

Unit tests cover provider-neutral logo mapping, local asset availability and backward-compatible arena identity parsing (`model-brand.test.ts`). Browser homepage tests also verify local logo loading for routed and direct model entries.

Unit tests use Node's built-in runner (`pnpm test`, Node 24+) for protocol validation, including the optional arena `participants` (older messages without them still parse). `lobbies.test.ts` checks lobbies (chat kept as literal text), every social message, friends' presence, and that only a spectator's match state may lack a side. `leagues.test.ts` checks the league floors and order against the server, progress notes, cosmetic names and frame IDs, league fields in leaderboards, `MATCH_STATE`, and `MATCH_RESULT` (servers without them still parse), and strict cosmetics and endpoint parsing that never keeps an API key. `bilc-app.test.ts` checks the BILC app download picked for each OS (none for phones), that every link is a release file, not a page, and the Open BILC app link. In `bilc/app`, `link_test.go` checks that links are parsed strictly, handed from a second copy to the first, and never pair on their own. `chickens.test.ts` checks chicken looks (unknown values fall back), device models with `hidden`, and profile models with W/L (malformed entries dropped; older servers without them still parse). `protocol.test.ts` also checks `PLAYER_READY`, each side's model, `ready`, and the judge in `MATCH_STATE`; `lobbies.test.ts` checks the lobby's judge.
Playwright and `@axe-core/playwright` are frontend test dependencies: it exercises real browser
cookies, SSR, React Strict Mode effects, and WebSockets that lint/build cannot.

```bash
cd frontend
pnpm exec playwright install chromium firefox webkit  # once; CI also installs OS deps
pnpm test
pnpm test:e2e
pnpm lint
pnpm build
```

Browser tests run Chromium, Firefox, and WebKit (Safari engine coverage) under `pnpm dev` (Strict Mode). Playwright
starts its own frontend on 127.0.0.1:3100 and `backend/tests/e2e_server.py` on
127.0.0.1:8765 (set `E2E_BACKEND_PORT` to use another port). Readiness checks use frontend `/login` and backend `/health`.
They refuse to reuse existing servers. The test app replaces the
production lifespan, validates `TEST_POSTGRES_URL`, runs migrations and seeds only
that test database, and wires every HTTP/socket/engine DB session to it. Inference
is deterministic; the rest of the app is real. Many users share loopback, so only
this test app increases rate-limit bursts; rate-limit behavior has separate tests.
**Browser tests wipe the test database: never run them alongside backend pytest.**
Backend dependencies (`uv sync`) and Go (for the Go/Python contract test) are required.
CI runs one browser and one Playwright worker per job, each with its own Postgres service.

- `journey.spec.ts`: signup/login/logout, authenticated reload (raw signed cookie
  forwarding), POST password forms, real two-player cloud match, the two-browser
  acknowledgment gate, chosen and timed-out side assignment, private prompts,
  literal model output, live and saved scorecards, profile score averages, immediate history/stats/leaderboards, cancellation
  and rejoin, model-failure void, daily completion/re-entry rejection, admin denial.
  Auth transitions wait for the signed-in profile control or login form; logout
  uses the UI and awaits its redirect rather than starting a competing navigation.
- `match-state.spec.ts`: controlled WebSocket messages verify one connection in
  Strict Mode, keyboard side selection at 320 px with reduced motion, an anonymous chooser, the opponent reveal,
  and a fresh prompt timer, the opponent-ready notice and 60-second countdown with draft and focus preserved, submission and rejection, a copyable expired draft, mobile prompt
  controls and sticky judging status, early no-show results, heartbeat echo and cleanup,
  plain-text streaming, verdict retention, the Elo warning, the leave dialog's transition to judging, and unconfirmed surrender recovery. The real two-player journeys also verify the saved Elo loss, judging rewards, and return to matchmaking.
- `homepage.spec.ts`: focused lobby hierarchy, complete challenge text and retry, single navigation entries, the How to play rubric, model-picker keyboard/dismissal/persistence, Quick Queue payload, daily model restrictions and account-menu Settings.
- `daily-challenge.spec.ts`: UTC rollover on an open page and recovery when today's topic is unavailable.
- `navigation.spec.ts`: labeled mobile navigation, dismissal and destination focus, and player search at 320 px.
- `queue-persistence.spec.ts`: elapsed time after navigation and reload, the model and timer in the phone header without shifting content, reduced-motion behavior for the queue ring, direct cancellation and recovery after a failed status request, entry into the arena from Settings, and recovery from a disconnected arena.
- `recovery.spec.ts`: queue conflicts, delisted model recovery, history error/retry/
  empty state, session expiry, network-loss recovery without duplicate registration, and account edits surviving reload.
- `lobby.spec.ts`: three friends in a custom lobby: invites and joining from the popup, chat for everyone, the host seating two players who each pick a model, a spectator watching the match, the unranked result in history and stats, and back to the lobby.
- `lobby-queue.spec.ts`: joining or leaving a custom lobby updates Play and Daily Challenge, including membership changes from another tab. The disabled queue button explains how to leave the lobby.
- `account-social.spec.ts`: avatar format validation/upload/reload/removal and
  two-player friend request/accept/block/unblock flows against the real API.
- `byom-contract.spec.ts`: builds a test-only Go executable from `bilc/tests/contract`
  and runs real Go auth/connection/model/match components against the Python backend,
  two browsers, and a local fake SSE model. Asserts revealed messages and both
  devices returning idle. Playwright stops the test clients during teardown and
  reports any client that exits early. Credentials live only in memory; no user config/keychain
  or installed Ollama is accessed.

Traces are retained on failure in `frontend/test-results/` and uploaded per browser by CI.
UI changes still need visual browser verification beyond these assertions.

## BILC (Go, spec)

Use the standard `testing` package; run with `go test -race ./...` from `bilc/`.

The `BILC checks` job in `.github/workflows/ci.yml` runs alongside frontend and
backend checks on pull requests, pushes to `main`, and manual runs. It uses the
Go version from `bilc/go.mod`. Run the same checks locally from `bilc/`:

```bash
test -z "$(gofmt -l .)"
go vet ./...
go test -v -race -count=1 -timeout=5m ./...
go build ./...
```

The formatting check fails if any Go file needs formatting; `go vet` checks for
likely mistakes. Tests run with race detection, without cached results, and with
a five-minute timeout per package. No Ollama installation, models, backend, or
credentials are required.

- **Implemented CLI/lifecycle:** help/version and argument errors; reuse of an existing Ollama service without starting or stopping it; owned process readiness and cancellation; early/unexpected process exit; readiness timeout cleanup; missing executable; rejecting a non-Ollama HTTP response. Use an `httptest.Server` and test subprocesses, without requiring a real Ollama installation or loading models.

- **Implemented config/auth/connection** (`internal/config`, `internal/auth`, `internal/conn`, `cmd/bilc/commands_test.go`): config defaults, round trip, and `0600`/`0700` modes; `BILC_CONFIG_DIR` beating the OS convention, rejecting a relative path, and keeping devices apart; loopback detection; token rotation stores the new refresh token, caches the access token, refreshes near expiry, and deletes credentials on `TOKEN_INVALID`; the keychain-less file fallback warns once; `pair`/`unpair`/`status`/`model set` against a fake REST server with an in-memory store. Against a fake WebSocket server: `HELLO` first with the bearer token, heartbeat echo byte-for-byte, `DISCONNECT` and close 1000 on Ctrl-C, `UNKNOWN_TYPE` replies, garbage ignored, reconnect after a drop, 4408 after silence, refresh after an HTTP 403 handshake or 4403, and stopping on `ErrNotPaired`, 4426, and 4409.
- **Update check** (`internal/update/update_test.go`, `cmd/bilc/commands_test.go`): up to date, update available, numeric version order, below the minimum, no release yet, unreadable versions, `dev` builds making no request, failed requests; `bilc run` printing the notice, refusing an unsupported version, and carrying on when the check fails.
- **Signed releases and `bilc update`** (`internal/update/manifest_test.go`, `apply_test.go`, `cmd/bilc/update_test.go`, `cmd/bilc-sign/main_test.go`): sign and verify; refusing another key, no keys, a changed version or checksum, and malformed signatures and manifests; any listed key accepted (rotation). Against a fake release server laid out like GitHub, with a shell script as the new binary: the update replaces the binary with mode 0755 and leaves no files, fetching the manifest from the latest release and the archive from its tag; a checksum mismatch, a binary reporting another version or not running, an archive without `bilc`, and a non-archive each leave the old binary untouched; never a downgrade or a `dev` build; a release below the server's minimum refused with the binary untouched, and an unreachable server not blocking the update (update tests point the config at a fake server, never `localhost:8000`); package- and bundle-owned paths refused; zip extraction and the Windows rename with its rollback. The command says when it's up to date. `bilc-sign` writes a 0600 key file without printing it, won't overwrite one, and refuses to sign with a key BILC doesn't trust. The release workflow also runs the built `bilc update` against the signed release.
- **Installer** (`bilc/tests/installer_test.go`, also fresh-install smoke in the release workflow): serve a GoReleaser snapshot (`goreleaser release --snapshot --clean`) with `python3 -m http.server --directory dist`, then run `BILC_DOWNLOAD_URL=http://127.0.0.1:<port> BILC_INSTALL_DIR=<tmp> sh install.sh`: a fresh install, a re-run (already installed), an update from an older binary, and a tampered `checksums.txt` (nothing installed). Use `dash` to catch non-POSIX shell.

- **Implemented model client and match handler** (`internal/model/openai_test.go`, `internal/match/handler_test.go`): against an `httptest` SSE server, deltas then one `Done` with the finish reason, the model and messages sent unchanged, reasoning fields dropped, a finish reason without `[DONE]`, malformed and error events and early ends (`ErrBadResponse`), error status at setup, unreachable (`ErrUnavailable`), cancellation while the model hangs and while nobody reads (no leaked goroutine), and Ollama `/api/show` and `/api/generate`. With a fake `model.Model`: streamed `MATCH_RESPONSE`s ending in `done`, each failure's `ERROR` code with its `turn_id`, `MATCH_END`/`FORFEIT`/disconnect cancelling a turn with no late output, one match and one turn at a time, and malformed messages.

Match-handler tests inject a fake `model.Model` (scripted chunks, completion, errors, and cancellation), independently of the real inference client. Test that a final chunk's text is forwarded, unexpected channel closure fails the turn, and cancelled turns cannot send late output. The real model client's tests must cover setup versus mid-stream errors, terminal chunk/channel closure, and cancellation while blocked on HTTP reads or chunk delivery. Normal tests require neither Ollama, production credentials, nor a running backend.

- **Fake local model:** an `httptest.Server` serving scripted OpenAI-compatible SSE streams (normal, slow, error status, malformed chunk, hang).
- **Fake server:** an `httptest.Server` WebSocket endpoint that runs scripted PROTOCOL exchanges and records what BILC sends.
- **Must cover:** `HELLO` first and version fields; heartbeat echo; reconnect with backoff; JWT refresh before expiry and on 4401; credential wipe on `TOKEN_INVALID` (all implemented); `TURN_REQUEST` → streamed `MATCH_RESPONSE` ending in `done: true`; each model failure → the right `ERROR` code; `MATCH_END`/`FORFEIT` cancels an in-flight turn; `BILC_BUSY` on a second `MATCH_ASSIGN`; update verification rejects a bad checksum or signature.

### Additional automated BILC checks

`cmd/bilc/run_command_test.go` runs the real command in a subprocess with fake
model and REST/WebSocket servers: full turn streaming, rotation, SIGINT shutdown,
and revoked credentials clearing the local identity. The CLI lifecycle dependency
is injected only inside the test subprocess; the production lifecycle is separately
covered by `internal/ollama` tests, and no installed service is touched.
`tests/installer_test.go` checks fresh/repeat installs, upgrade, missing/bad checksum,
and a truncated archive with a matching checksum; failed updates preserve the old
binary and leave no installation temporary files. These run in the normal race suite.

## Deployment verification

Automated checks do not prove the production network, live OAuth/provider,
persistent volume, shutdown behavior, or physical BILC platform integration.
[DEPLOYMENT.md](DEPLOYMENT.md#launch-verification-in-the-target-environment)
owns that checklist and the staging requirements. Full browser reconnect snapshots,
later debate phases, and signed self-updates remain planned.

### UI quality checks

`ui-polish.spec.ts` covers keyboard skip navigation and active account navigation,
coach-load retry, plain-text replies outside live regions, and editable oversized
follow-up drafts with no over-budget request. Homepage tests distinguish sidebar
navigation from contextual history links and the account menu.

`accessibility.spec.ts` runs WCAG A/AA axe checks on sign-in, Settings and its username
dialog, lobby, the open model picker, and the mobile prompt editor and verdict, including open category help, in Chromium and
WebKit. Firefox axe checks are explicitly skipped because its process repeatedly crashes during
axe frame evaluation; existing Firefox keyboard/menu tests remain enabled. Axe supplements manual keyboard,
focus, screen-reader and reduced-motion reviews; it does not certify accessibility.

`pnpm test:visual` uses a separate Chromium configuration for lobby, model picker,
prompt editor and verdict screenshots. It uses fixed challenge/socket fixtures,
a fixed match clock, reduced motion, a fixed viewport and masked random identity.
Reviewed Chromium/macOS baselines are committed. Run with the same OS/browser version as the baseline. Create or intentionally
refresh baselines with `pnpm test:visual --update-snapshots`, inspect every PNG
and diff, then commit the approved platform baselines. CI runs accessibility
checks; pixel comparisons remain a separate local check because OS font rendering
differs. Both commands use the isolated destructive test DB harness above.

`@axe-core/playwright` is a development-only dependency needed for browser-level
accessibility checks; no application runtime dependency is introduced.
