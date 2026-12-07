# Contributing

Read [AGENTS.md](AGENTS.md) first. Its "Required reading" table and guardrails apply to every change, whether a human or an LLM writes it.

## Setup

Prerequisites: Python ≥ 3.14, [uv](https://docs.astral.sh/uv/), Node.js LTS, pnpm, PostgreSQL. For `bilc/` and the BYOM arena only: Go (the version in `bilc/go.mod`) and [Ollama](https://ollama.com).

**Database**

```bash
createdb chickenfaight
createdb chickenfaight_test   # for `uv run pytest`; tables are created by the tests
```

**Backend** (http://localhost:8000)

```bash
cd backend
cp .env.example .env        # fill in Postgres credentials, Google OAuth, SESSION_SECRET, BILC_JWT_SECRET, INFERENCE_API_KEY
uv run fastapi dev app/main.py
```

`uv run` installs dependencies from `uv.lock`, and startup applies database migrations, so this one command is also how you catch up after every `git pull`. If startup reports a reset or a schema problem, see "Changing the schema" in [backend/BACKEND.md](backend/BACKEND.md).

Google OAuth: create an OAuth 2.0 Web client in Google Cloud Console with redirect URI `http://localhost:8000/auth/google/callback`. Generate `SESSION_SECRET` and `BILC_JWT_SECRET` (a different value) each with `openssl rand -hex 32`. Startup fails without them.

The judge must be a free OpenRouter model that supports structured outputs with reasoning disabled. OpenRouter's free list changes. If every match is voided with "the judge failed" and the log shows a 404 such as "This model is unavailable for free", set `INFERENCE_JUDGE_MODEL` in `.env` (e.g. `nvidia/nemotron-3.5-super-vl:free`) and restart. To find candidates, look for `:free` models whose `supported_parameters` include `structured_outputs` at https://openrouter.ai/api/v1/models.

`BYOK_ENCRYPTION_KEYS` encrypts the API keys players save with their own endpoints (BYOK). Generate one with `python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`. Without it, saving a key returns `BYOK_UNAVAILABLE`. To try an endpoint on your own machine (an Ollama or LM Studio server), also set `BYOK_ALLOW_PRIVATE_NETWORKS=true`; never in production.

`BILC_MIN_SUPPORTED_VERSION` (optional, default `0.1.0`) refuses older BILC clients. Locally built BILC reports version `dev`, which is accepted only with `APP_ENV=development`.

**Debate topics**

Matches need at least one active topic; with none, a match fails with "No active topic found". Migrations create an empty `topics` table, so load topics once after setup, and again whenever your local database is reset:

```bash
cd backend
uv run python -m app.db.seed topics.example.txt
```

Each line of the file is `category | topic | pro position | con position`; `#` lines and blank lines are ignored. Re-running is safe: topics already in the database are skipped. Add `--inactive` to load topics that won't be picked for matches yet. Details are in [backend/BACKEND.md](backend/BACKEND.md), under "Changing the schema".

**Free OpenRouter models**

After migrations have run, populate the model catalogue from OpenRouter:

```bash
cd backend
uv run python -m app.db.seed_models
```

This also creates each model's ladder, which it can't be played without. If every cloud model says "That arena is no longer available" and the backend logs "has no ladder", your models predate this step: run `uv run python -m app.db.seed_ladders`, or this command again.

Only the models tested to work, listed in `app/db/arena_models.txt`, are imported. To add one, test it with real turns first (the file says how) and add its ID. The file's order is the arena order, and its first model is the default for new players. Re-running updates existing models without duplicates, deactivates models that are unlisted, no longer free, or that always reason (they return if that changes), and leaves models you deactivated by hand off. Run it again if a model starts failing with "the debate model failed". All imported models belong
to a single provider row with slug `openrouter`; model authors are not providers.
See [backend/BACKEND.md](backend/BACKEND.md) for filtering and update behavior.
Free does not mean unlimited: OpenRouter caps free variants at 20 requests/minute
and 50/day (1,000/day after purchasing $10 in credits), and upstream providers may
also rate-limit concurrent turns. Paired-turn tests establish current availability only.

**League players (optional)**

To see every league on the leaderboards and in profiles, add development players (`APP_ENV=development` only):

```bash
cd backend
uv run python -m app.db.seed_leagues --champion your_tag
```

It adds two players per league across both ladders, makes them friends with every existing player, and makes `your_tag` a Champion with every title and frame.

**Leagues at a glance.** Each ladder (Cloud, and BYOM / BYOK) ranks players into Bronze (below 925 Elo), Silver (925), Gold (1050), Platinum (1150), Diamond (1250), and Champion (1400) after 3 placement matches. Promotion is immediate; a demotion waits for a second result below the floor. Reaching a league for the first time unlocks its title and three avatar frames for good. The rules and their reasoning are in [PROTOCOL.md](PROTOCOL.md), "Leagues".

**Frontend** (http://localhost:3000)

```bash
cd frontend
cp .env.example .env.local
pnpm install
pnpm dev
```

Open http://localhost:3000/login to check the frontend.

## Branches and PRs

- Branch per user story: `us-<number>` (e.g. `us-16`), from `main`.
- Open a PR into `main` that names the user story and its tasks. There is no required reviewer; ask a teammate when a change is risky.
- CI runs on every PR and push to `main`. The `protect-main` GitHub ruleset requires
  **Frontend checks**, **Backend tests**, **Browser tests**, and **BILC checks**
  before updating `main`, with the branch up to date. Browser tests cover Chromium,
  Firefox, and WebKit and must pass; do not mark them optional or skip them by path.
- Before opening a PR, confirm:
  - The change follows AGENTS.md guardrails and the doc for each area touched.
  - Any doc made wrong by the change is updated in the same PR: contracts in PROTOCOL.md, schema in BACKEND.md, structure/style in FRONTEND.md or BILC.md.
  - PLANNED tags are removed for anything the PR implements.
  - Model changes include a reviewed Alembic migration; no merged migration was edited (see BACKEND.md).
  - `main` is merged into the branch and `uv run pytest` passes (it fails on missing or unmerged migrations).
  - Tests per TESTING.md pass, and UI changes were used in a browser.
  - No secrets, `.env` files, or generated files (`.next/`, `.venv/`, `__pycache__/`) are committed.

## BILC

Run BILC from source, with the backend and frontend running. Get `<code>` from http://localhost:3000/bilc; the server defaults to http://localhost:8000.

```bash
ollama pull llama3.2:3b     # llama3.2:1b often refuses to argue; try 3B or larger
cd bilc
unset BILC_CONFIG_DIR      # first device uses the default config directory
go run ./cmd/bilc pair <code>
go run ./cmd/bilc model set --model llama3.2:3b
go run ./cmd/bilc run       # leave running; the BILC page shows the device online
```

To offer more than one model from this device, add each (`go run ./cmd/bilc model add qwen3:1.7b`) and restart `run`; Play then lists every model under the device. Name and dress each model's chicken on the BILC page or your profile.

**Desktop app.** `bilc/app/` is a Fyne window over these same commands. It needs cgo and, on Ubuntu, `sudo apt install gcc libgl1-mesa-dev xorg-dev libxkbcommon-dev libwayland-dev` once. Then build the CLI and run the app with it:

```bash
cd bilc && go build -o bilc ./cmd/bilc
cd app && BILC_PATH="$PWD/../bilc" go run .
```

The app opens http://localhost:3000 for pairing codes unless built with `-ldflags "-X main.siteURL=..."`, and can be pointed elsewhere under Advanced. To build the one-file download players get (with the CLI inside), run `bilc/app/package.sh`; on Ubuntu it writes a `.deb` and a plain binary to `bilc/app/dist/`.

**Two sessions on one machine (macOS and Linux).** A BYOM match needs two players, each with a separately paired device. `BILC_CONFIG_DIR` overrides the entire BILC config directory with an absolute path. On macOS, the default is `~/Library/Application Support/chickenfaight/bilc`; `XDG_CONFIG_HOME` has no effect. Use `BILC_CONFIG_DIR` for the second device on either OS.

Sign up a second account in a private window, get a fresh pairing code there, and in a second terminal run from the repository root:

```bash
cd bilc
export BILC_CONFIG_DIR="$HOME/.bilc-b" # only this terminal; keep it set for every bilc command here
go run ./cmd/bilc pair <code> --name device-b
go run ./cmd/bilc model set --model llama3.2:3b
go run ./cmd/bilc run
```

Leave `BILC_CONFIG_DIR` unset in the first terminal. When reopening the second terminal later, export the same path again before running BILC. Pair it separately; copying the first device's config would reuse its identity. Both devices can use macOS Keychain because tokens are stored under distinct device IDs.

Both sessions can share one Ollama and model. Pick **Bring your own model** in both windows and join. To clean up, stop both runs and run `go run ./cmd/bilc unpair` in each terminal, with the variable still set in the second, since that also removes its keychain entry. Then remove `~/.bilc-b` if no longer needed, run `unset BILC_CONFIG_DIR` in the second terminal, and Revoke both devices on the BILC page.

The commands above use the current source. If using `./bilc` instead, rebuild it after pulling this fix with `go build -o bilc ./cmd/bilc` from `bilc/`; an older binary will ignore the new variable.

Credentials go in the system keychain, or `credentials.json` (mode 0600) in the config directory when there is none. Run `go test -race ./...` from `bilc/` before a PR; [TESTING.md](TESTING.md) has the full checks.

## Deployment and releases

Production topology, configuration, release commands, rollout/recovery, and launch
checks are maintained in [DEPLOYMENT.md](DEPLOYMENT.md).
Frontend and backend versions move together under `app/vX.Y.Z`. The release script
pushes the version bump commit and its tag together, subject to the repository
ruleset. `bilc/vX.Y.Z` releases remain independent.

## Design review skills

Repository-local skills in `.agents/skills/` provide `web-design-guidelines`,
`impeccable`, and `chickenfaight-ui-review`. Start with the project review skill
for a screen audit; use Impeccable for targeted critique or polish. Existing
`frontend/FRONTEND.md` remains the design source of truth. Do not generate
new top-level product/design docs. Sources and update notes are in
`.agents/skills/SOURCES.md`. Skills are available on the next agent turn.
