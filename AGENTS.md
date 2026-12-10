# Chicken fAIght — Agent Guide

Competitive debate platform: two players each write **one prompt** that steers an LLM through a debate; an **AI judge** picks the winner; players are ranked by **Elo on two ladders** (cloud models, and their own models) and placed in **leagues** from Bronze to Champion. A **BYOM** arena lets users pit their own model: one running on their machine, connected through the **BILC** desktop client, or any OpenAI-compatible API with their own key (**BYOK**).

This file is the entry point. It is architectural only; details live in the linked docs.

## Required reading

Before changing anything in a row below, read the linked doc. If your change contradicts it, update the doc in the same change (or stop and ask). Docs are the source of truth; code that disagrees with them is a bug in one or the other.

| You are touching | Read first |
|---|---|
| Anything | this file, [CONTRIBUTING.md](CONTRIBUTING.md) |
| `frontend/` | [frontend/FRONTEND.md](frontend/FRONTEND.md) |
| `backend/` (API, DB, game engine) | [backend/BACKEND.md](backend/BACKEND.md) |
| `bilc/` | [bilc/BILC.md](bilc/BILC.md) |
| Any HTTP route, WebSocket message, or inference call | [PROTOCOL.md](PROTOCOL.md) |
| Tests | [TESTING.md](TESTING.md) |
| Deployment, hosting, or releases | [DEPLOYMENT.md](DEPLOYMENT.md) |

Items tagged **PLANNED** in any doc are specified but not yet built. Build them as specified. When you implement one, delete its PLANNED tag in the same change (PROTOCOL.md instead marks shipped items "(implemented)").

## Repository layout

```
AGENTS.md          this file (CLAUDE.md imports it)
CONTRIBUTING.md    setup, branches, PRs
PROTOCOL.md        every contract between components
TESTING.md         test strategy per component
DEPLOYMENT.md      production configuration, releases, operations
backend/           FastAPI server: REST API, matchmaking, game engine, DB access (Python, uv)
frontend/          Next.js web app (TypeScript, pnpm)
bilc/              BYOM Interface Layer Client (Go CLI; partially built)
```

## Components

- **Frontend web app** (`frontend/`): all player UI — login, game selection, live debate view, leaderboard, profile, BILC pairing. Talks to the server over REST and one WebSocket per match.
- **API server** (`backend/`): accounts, Google OAuth, sessions, matchmaking, Elo, leagues and cosmetics, persistence, BILC pairing/tokens, saved endpoints (BYOK). Spawns one game engine per match.
- **Game engine** (`backend/app/engine/`, partially built): runs one match — connects both players, collects prompts, alternates model turns, streams output, calls the judge, extracts the verdict, reports the result. Built so far: asynchronous challenges (`app/engine/async_engine.py`: a one-player engine that posts one and an engine that plays one against its stored prompt); two rounds, an opening then a response to the opponent's opening, each capped at 160 characters, revealed together, typed out, and followed by a five-second pause (cloud, or each player's own BILC device or saved endpoint in the BYOM arena), judging, retries and void on cloud model failure, forfeit on device failure or resign, saving results and Elo. The `closing` phase is unused. Lives in the server process but is kept separate from general platform code.
- **BILC** (`bilc/`, partially built): Go CLI on the user's machine. Holds a persistent WebSocket to the server and forwards turn requests to the user's local OpenAI-compatible model. Built so far: pairing, token rotation, the connection, and playing opening turns from local Ollama, with several models offered per device. The **BILC app** (`bilc/app/`) is a small Fyne window whose buttons run those same commands and show their output.
- **Database**: PostgreSQL, accessed only through the backend.
- **Social socket and lobbies** (`backend/app/services/social.py`, `lobbies.py`): one WebSocket per signed-in tab for friends' presence, lobby invites, chat and changes; lobbies are held in server memory and start unranked custom matches that other members can watch.
- **External services**: Google OAuth; an OpenAI-compatible inference provider chosen by env: OpenRouter (the default) or Purdue GenAI Studio for development; players' own saved endpoints (BYOK).

## Design decisions

| Decision | Choice | Why |
|---|---|---|
| Ranking | Elo | Predicts win probability; standard for 1v1 |
| Ranking scope | Two ladders: Cloud (every cloud model shares one Elo and one queue; each player plays the model they picked) and BYOM / BYOK | Enough players per ladder for leagues to mean something; your own model never inflates a cloud rating |
| Leagues | Six tiers by Elo floor per ladder; 3 placement matches; immediate promotion; demotion after two results in a row below the floor; unlocks are permanent | See PROTOCOL.md, "Leagues"; floors fit a pool of SD ≈ 150 |
| Winner | AI judge | Instant verdicts; tunable criteria |
| Prompts per match | One per player | Fast resolution |
| Frontend | Next.js + React Context + Tailwind | See FRONTEND.md |
| Backend | FastAPI, async SQLAlchemy, Pydantic | asyncio concurrency, OpenAI SDK support |
| Database | PostgreSQL; JSONB only for provider/model metadata | Relational core data, flexible metadata |
| Schema changes | Alembic migrations, applied on server startup | Local DBs stay in sync without coordination; see BACKEND.md |
| BYOK keys | Players' API keys AES-256-GCM encrypted (`BYOK_ENCRYPTION_KEYS`), bound to their row, never returned; endpoint calls only to public addresses, no redirects, capped responses | A leaked database or hijacked session can't reveal or redirect a key; player URLs can't reach the server's network |
| Inference | Any OpenAI-compatible provider, streamed; endpoint set by `INFERENCE_BASE_URL`; argument model selected from the database; judge set by `INFERENCE_JUDGE_MODEL` | OpenRouter for many models including free ones; GenAI Studio for development without OpenRouter's daily cap |
| Models | Database-selected argument model and independently configured judge, never `openrouter/free`; arenas limited to the tested list in `backend/app/db/arena_models.txt`; OpenRouter-only options sent only to OpenRouter | Random routing hit safety classifiers and reasoning models; other providers reject unknown options |
| Model failures | Retry a turn or verdict once, then void the match | The platform's fault, so no Elo change |
| Web sessions | Random token in a signed HTTP-only cookie; only its SHA-256 hash is stored server-side; 14 days; logout deletes it | Logout and expiry really end a session; `/auth/me` validates it |
| Public routes | Allowlist of 9 (`/health`, Google login/callback, password signup/login, logout, BILC register/token, which carry their credential in the body, and BILC's latest-release check), enforced by `tests/integration/test_route_auth.py`; API docs only in development | A new route can't ship public by accident |
| Rate limits | In-memory token buckets: per signed-in user on routes that read other users' data or edit friends; per IP for signup; per IP, per IP and tag pair, and per tag for password sign-in | Slows scraping and password guessing; one process, like matchmaking |
| Passwords | Sent as typed over HTTPS; the server stores a salted scrypt hash (stdlib); one generic error for every failed sign-in | A client-side hash would itself be the password; no account enumeration |
| Friends | Mutual: one player sends a request, the other accepts; any number of friends; each list visible only to its owner | Nobody becomes your friend without agreeing; no scraping friend graphs |
| Tags vs usernames | Permanent unique `tag` (URLs, sign-in) plus a changeable, non-unique `username` (display); search matches both | Players can rename without breaking links or logins |
| Daily challenge | One PvP queue per day across all models (each player keeps the model they picked) with a UTC-daily topic and an engine-enforced twist; points, streaks, and a once-a-day bonus recorded from saved match results | Same challenge for everyone; awards can't be double-counted |
| Profile pictures | Uploads re-encoded to 256×256 WebP with Pillow and stored in Postgres (`avatars`) | Strips EXIF/GPS and disguised files; no separate file storage |
| Tips coach | Stateless streamed chat; conversation kept only in the browser | Nothing to store or leak; capped per request |
| Asynchronous challenges | After 120 s in the Cloud or Quick Queue a player may post a side and prompt; a player alone in those queues answers the oldest one live; the result reaches the poster as a notification; 12 h expiry; one per player; cloud only | No one waits forever on a quiet ladder. The one stored prompt is encrypted and deleted with the result, so prompts stay private |
| Match concurrency | One asyncio task per match (the design doc's "thread") | No OS threads in an async server |
| Live output | Provider → server via SSE; server → browser/BILC via WebSocket | Players watch the debate stream |
| BILC language | Go, static binaries | Goroutines/timeouts, cross-platform |
| BILC app | Fyne (cgo) in its own module, a thin shell over the CLI's commands; unsigned per-OS builds | One native window on all three OSes without a web stack; the CLI stays static and remains the only code that talks to the server |
| Chickens | Each device model and saved endpoint has a name and a chicken (color, shape, hat), shown on profiles; devices have none | Players recognize their models at a glance; nothing but names and model IDs is public |
| BILC auth | One-time pairing code → device with a rotating refresh token (hash stored; reuse revokes) → 15-min HS256 access JWT for the socket | Revocable per device; a leaked token is caught when either copy is reused |
| App releases | Frontend and backend share a version and `app/v*` tag; CI gates the backend image and shared GitHub Release; build the frontend from the same tag | Keeps deployed components paired; see DEPLOYMENT.md |
| BILC releases | `bilc/v*` tag → GoReleaser builds + SHA-256 `checksums.txt` and an ed25519-signed manifest → GitHub Release; `install.sh` checks the SHA-256 and installs; `bilc update` installs only releases signed by a key compiled into BILC | No infrastructure of our own; a compromised server or release page can't push a binary to devices |

## Glossary

Use these terms exactly, in code and docs.

- **match** — one debate between two players. Use "debate" only in UI copy.
- **tag** — a user's permanent unique identifier (`users.tag`), set once. Used in URLs and password sign-in, and searchable.
- **username** — a user's changeable display name (`users.username`); not unique, but searchable. Never use it to identify a user.
- **player** — a user in a match; each is assigned a **side**: `pro` or `con`.
- **turn** — one model generation for one side in one **phase**: `opening`, then `rebuttal` ("Response" in the UI); `closing` is reserved and unused.
- **ladder** — an Elo pool: `cloud-arena` (all cloud models) or `byom-arena` (devices and saved endpoints).
- **league** — a player's tier on a ladder (`bronze` … `champion`), from their Elo with placement and a demotion buffer.
- **endpoint** — a player's saved OpenAI-compatible URL, model, and optional key, for the BYOM arena (BYOK).
- **judge** — the server-chosen model that returns the verdict.
- **BILC** — the BYOM Interface Layer Client. Not "proxy" or "runner". Its GUI is the **BILC app**.
- **device model** — one local model a device offers (`bilc_device_models`); with saved endpoints, these are a player's "models", each drawn as a **chicken**.
- **engine** — the game engine for one match.
- **async challenge** — a posted side and prompt waiting for an opponent (`async_challenges`); its author is the **host**, the player who answers it the **guest**. Use "challenge" alone only for the daily challenge.
- **notification** — a message for one player about something that happened while they weren't watching (`notifications`).
- **lobby** — a custom lobby: up to 8 friends, two of them seated for an unranked **custom match** with any models. Not "room" or "party". FRONTEND.md also calls the home page (`/`) the lobby, so say "custom lobby" where it could be confused.
- **spectator** — a lobby member who watches a custom match without playing.

## Guardrails (do not)

- Do not trust anything from a client, a player prompt, or model output. Player prompts and all model output (especially BYOM) are untrusted text.
- Do not let a player prompt reach a model except through the engine's `format_game` wrapper (matches) or `format_tips` in `app/services/tips.py` (the tips coach, which only adds user/assistant turns after a fixed system prompt). Do not show player prompts to the judge.
- Do not render model output as HTML or Markdown. Plain text only.
- Do not add a route, WebSocket message, or field that is not in PROTOCOL.md; add it there first.
- Do not add a route without deciding its auth. Default is authenticated. A public route must go in PROTOCOL.md and the allowlist in `test_route_auth.py`; a route exposing other users' data needs a rate limit (`app/api/rate_limit.py`).
- Do not put secrets in code, logs, or commits. Config comes from env via `backend/app/config.py`; only `.env.example` is committed.
- Do not log tokens, cookies, pairing codes, or full prompts.
- Do not store tokens or codes in plaintext; store hashes.
- Do not build SQL with string formatting; use SQLAlchemy.
- Do not change a model without a reviewed Alembic migration in the same change, and never edit a migration that is already on `main` (BACKEND.md, "Changing the schema").
- Do not add dependencies, frameworks, or UI libraries without a reason stated in the PR.
- Do not call an inference provider outside `backend/app/inference/`. Call a player's endpoint only through `endpoint_client.py`, which enforces the address rules. Never log, return, or store a decrypted API key. Do not hard-code model IDs or provider URLs; read them from `settings`.
- Do not run the app's startup in tests (`with TestClient(app)`, or calling `lifespan`): it migrates, and in development may reset, the real database in `POSTGRES_URL`.
- Do not hand-edit the block between the `nextjs-agent-rules` markers in `frontend/AGENTS.md`.
- Do not create new top-level docs; extend the existing ones and keep them short.
