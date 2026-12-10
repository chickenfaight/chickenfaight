# Deployment

Production checklist for the current implementation. No hosting provider, domain,
reverse-proxy configuration, or automatic rollout is supplied by this repository.
Choose and validate those before launch. Local setup is in
[CONTRIBUTING.md](CONTRIBUTING.md); automated checks are in [TESTING.md](TESTING.md).

## Topology and capacity

- Run **one backend process and one active backend instance**. Matchmaking,
  assignments, live engines, BILC connections, social sockets and presence, custom
  lobbies, and rate limits are process-local.
  Sticky sessions alone do not make multiple instances safe. Disable overlapping
  rolling deployments and autoscaling until shared-state coordination exists.
- Run PostgreSQL on private networking with persistent storage, restricted access,
  backups, and a tested restore procedure. Configure transport encryption as
  required by the database host. Budget connections for the backend pool and
  migration/administrative jobs.
- Run the Next.js frontend with a Node server (`pnpm build`, then `pnpm start`),
  not a static export: authenticated pages use Server Components. Use the pinned
  pnpm version and Node version used by CI; install with the frozen lockfile.
- Size compute, disk, database, and inference quotas using concurrent matches,
  long-lived sockets, avatar storage, and pending-result growth. Configure budget
  alerts. Provider throttling/queues can cause match timeouts even with idle CPU.

## Public URLs, TLS, and the reverse proxy

- Provision DNS and valid HTTPS certificates; verify renewal and WSS connections.
  Keep backend/database ports private behind the proxy where possible.
- Prefer **one public origin**, routing `/auth/*` and `/v1/*` to the backend and
  other app routes to Next.js. Route backend health checks explicitly so they do
  not accidentally hit the frontend's separate `/health` page.
- The session cookie is currently host-only, HTTP-only, and SameSite=Lax.
  Frontend SSR forwards the incoming browser cookie to the backend. Separate
  frontend/API hostnames therefore require a deliberate cookie/proxy change:
  an API-only host cookie is absent on frontend requests, even if CORS allows
  browser API calls. Do not assume subdomains or unrelated domains work unchanged.
- Set `FRONTEND_URL` to the exact public frontend origin (scheme, hostname, port).
  It governs CORS, browser WebSocket Origin checks, and frontend redirects.
- Set `NEXT_PUBLIC_BACKEND_URL` **before building** the frontend. It must be an
  absolute URL reachable both by browsers and by the Next.js server; it is public,
  not a place for secrets. With a shared origin, use that public origin and ensure
  server-side traffic can reach it too. Rebuild when this value changes.
- Preserve Host and configure forwarded scheme/client-IP headers. Trust forwarded
  headers only from the actual proxy; prevent direct clients from spoofing them.
  Verify IP rate limits do not see every user as the load balancer.
- Enable WebSocket upgrades for match and BILC routes and allow long-lived
  connections. Idle/read timeouts must accommodate 15-second heartbeats, the
  120-second prompt window, and inference/judge waits; avoid proxy buffering of
  streamed responses (including the tips coach). Check provider/network timeouts
  against the engine limits in [PROTOCOL.md](PROTOCOL.md).

## Runtime configuration and secrets

Start from [backend/.env.example](backend/.env.example) and
[frontend/.env.example](frontend/.env.example); inject real values through the
hosting environment/secret store, never committed files or frontend variables.

| Backend setting | Production requirement |
|---|---|
| `APP_ENV` | Explicitly `production`; never `development`, which permits destructive local DB resets |
| `POSTGRES_URL` | Production PostgreSQL connection URL; protect credentials and configure host-required TLS |
| `SESSION_SECRET` | Strong, stable random secret; generate with `openssl rand -hex 32`. It also derives the key for posted asynchronous challenges' prompts, so changing it gives up every challenge still waiting (their authors are notified) |
| `ADMIN_USER_IDS` | Optional comma-separated UUIDs of verified accounts granted topic administration. An empty list grants nobody. |
| `BILC_JWT_SECRET` | Independent strong random secret generated the same way |
| `BYOK_ENCRYPTION_KEYS` | One or more base64 32-byte keys, comma-separated, encrypting players' saved API keys; generate with `python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`. Keep it stable and backed up separately from the database: losing it makes every saved key unreadable (players must enter them again). To rotate, put a new key first, keep the old one after it until every endpoint has been re-saved, then remove it |
| `BYOK_ALLOW_PRIVATE_NETWORKS` | Unset or `false`. `true` lets players' endpoints reach private networks and plain HTTP, for local development only |
| `SECURE_COOKIES` | `true` with HTTPS |
| `FRONTEND_URL` | Exact public frontend origin |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Credentials for the production Google OAuth application |
| `INFERENCE_BASE_URL`, `INFERENCE_API_KEY` | Selected OpenAI-compatible provider and server-only key |
| `INFERENCE_JUDGE_MODEL` | Explicitly select and test a model supporting structured verdicts |
| `MATCH_RESULT_DIRECTORY` | Absolute path to persistent storage writable by the backend user |
| `BILC_MIN_SUPPORTED_VERSION` | Released compatible minimum; `dev` clients are rejected outside development |
| `BILC_RELEASES_URL` | Override only if releases come from a different repository |

Keep `TEST_POSTGRES_URL` and test credentials out of production jobs. Test utilities
wipe their test database; never run them against deployment data. Maintain secrets
across restarts; plan rotations because changing signing secrets invalidates
sessions or BILC access tokens.

Register the exact public `/auth/google/callback` URL in Google Cloud Console and
configure consent/publishing and authorized users/domains as appropriate. The
callback URL is derived from the incoming request, so proxy Host/scheme must be
correct. `GOOGLE_REDIRECT_URI` in the example file is **not read by the app**;
setting it alone does not configure the callback. Test the actual Google flow.
Before upgrading from tag-based grants, verify each administrator's account identity
and set `ADMIN_USER_IDS` to the corresponding `users.id` values. The account's
authenticated `GET /auth/me` response also includes its ID. Restart the backend
after changing grants and verify `is_admin` for the intended accounts.

## Database initialization and inference

1. Back up an existing database before an upgrade. Start only one backend:
   Alembic migrations run automatically before requests are accepted. A failed
   migration prevents startup; inspect logs rather than enabling development
   resets. Schema workflow and failure cases are in
   [BACKEND.md](backend/BACKEND.md#changing-the-schema).
2. After migrations, provision at least one active topic and the model/ladder
   catalogue. From `backend/`, with the intended deployment environment:

   ```bash
   uv run python -m app.db.seed topics.example.txt
   uv run python -m app.db.seed_models
   ```

   Review topics before making them active. `seed_models` provisions model ladders;
   `uv run python -m app.db.seed_ladders` repairs older catalogues. These are
   explicit administrative jobs, not automatic container startup steps.
3. Test the selected argument models and judge against the real provider. Catalogue
   selection does not guarantee a different provider serves the same model IDs.
   Never use `openrouter/free`. Confirm structured verdicts, terminal stream
   completion, available quotas, costs, concurrency, and failure handling. Recheck
   availability when importing models or changing provider configuration.

## Result journal, backups, and recovery

- Mount `MATCH_RESULT_DIRECTORY` on a **persistent filesystem supporting atomic
  rename and fsync**, retained across process/container replacement. The default
  `~/.local/share/chickenfaight/results` resolves under `/home/appuser` in the
  backend image; its container filesystem alone is not durable across replacement.
- Provision ownership for the non-root backend user. The app uses 0700 directories
  and 0600 files and checks directory preparation at startup. Test the real mount,
  permissions, available space, and durability; do not share it between processes.

  With Docker, set `BACKEND_IMAGE` to the release image digest reference and
  supply the runtime settings in `backend.env`. The image prepares the default
  journal directory for `appuser`, and Docker initializes a fresh named volume
  from that directory.

  ```bash
  docker run --name chickenfaight-backend --env-file backend.env \
    --env MATCH_RESULT_DIRECTORY=/home/appuser/.local/share/chickenfaight/results \
    --mount type=volume,source=chickenfaight-results,target=/home/appuser/.local/share/chickenfaight/results \
    "$BACKEND_IMAGE"
  ```

  Reuse `chickenfaight-results` when replacing the container. For a bind mount
  or an existing volume, ensure the mounted directory is owned by the container's
  `appuser` before starting the backend.
- Decided results are journaled before acknowledgement, committed atomically to
  PostgreSQL, and removed after commit. A worker retries pending entries every
  5 seconds with a 10-second timeout per DB write. Replay is idempotent; a crash
  after commit but before removal does not award twice.
- During outages, verdicts can precede saved history. Monitor pending count/age,
  disk use, and replay errors. Invalid entries remain for investigation; do not
  blindly delete journals to clear alerts. Back up the journal alongside the DB
  and test coordinated restoration. Old DB backups plus already-cleared journals
  cannot reconstruct newer committed results.
- Recovery requires both retained journal storage and an available database. It
  does not recover unfinished matches, termination before journaling finishes,
  or lost/corrupt storage. Implementation details remain in
  [BACKEND.md](backend/BACKEND.md#durable-result-recovery).

## Releases

### App (frontend + backend)

Frontend and backend share one stable `X.Y.Z` version and one `app/vX.Y.Z` tag,
even when only one component changed. BILC versions are independent. CI checks
that `frontend/package.json`, `backend/pyproject.toml`, and the backend entry in
`backend/uv.lock` agree. App release also requires an exact match with the tag.
Separate `frontend/v*` and `backend/v*` tags do not trigger an app release.

The release script uses Git, Python 3.11+, and, for app bumps, `uv` and `npm`.
Run it from a clean local `main` that matches GitHub's `origin/main`.

1. Release a bump with `major`, `minor`, or `patch`:

   ```bash
   python3 .github/scripts/release.py app minor
   ```

   The script bumps the shared version, verifies the three version files,
   commits them with the message `[app release] X.Y.Z`, creates an annotated
   `app/vX.Y.Z` tag on that commit, and pushes
   `main` and the tag in one atomic operation. The account running the script
   must be allowed to push under the `protect-main` ruleset. If GitHub rejects
   the push, both refs stay local. After resolving the rejection, retry with
   `git push --atomic --no-follow-tags origin main refs/tags/app/vX.Y.Z`,
   substituting the actual tag.

   Use `python3 .github/scripts/release.py app publish` to tag a version already
   on `origin/main` whose CI has passed.

2. The **App release** workflow (`.github/workflows/build.yml`) waits up to 20
   minutes for the CI run triggered by a push to `main` for the exact tagged
   commit. If CI fails or is cancelled, rerun the failed CI checks and then rerun
   App release. If the wait times out, rerun App release once CI passes.
   After CI passes and the tag version is verified, the workflow publishes
   the versioned `ghcr.io/chickenfaight/backend` image for **linux/amd64**
   and **linux/arm64** and create the shared GitHub Release with source archives
   and the multi-platform image digest. Check the manifest before deploying an
   older release or deploying to a new architecture.
   It leaves GitHub's global Latest release unchanged so BILC distribution stays
   independent. Other architectures need a separate image build.
3. Build the frontend from that same tag using Node 24 and the pinned pnpm:

   ```bash
   git switch --detach app/v0.1.0
   cd frontend
   pnpm install --frozen-lockfile
   NEXT_PUBLIC_BACKEND_URL=https://your-app.example pnpm build
   pnpm start
   ```

   Replace the URL with the actual deployment origin. Configure registry pull
   access and deploy the backend by its recorded digest. Deploy both components
   from the same app release using the rollout procedure below; the workflow
   does not deploy either component directly or publish a frontend image.

Do not move or reuse a published tag. A failed CI run publishes nothing. If image
publication succeeds but GitHub Release creation fails, inspect the published
digest before retrying; images and GitHub Releases are separate operations.
Keep the previous frontend build, backend digest, and configuration for recovery.

### Purdue Dahj with udocker

Dahj runs ARM64 backend and PostgreSQL containers with udocker, and builds
Next.js from the matching release tag with Node 24 and the release's pinned
pnpm. The deployment root is `/u/scratch2/$USER/cs407-deploy`. PostgreSQL and
the match journal are reused across deployments. A fresh installation creates an
empty database. Moving from the previous deployment in `/tmp` requires a
database restore if you need the old accounts or match history.

| Directory | Contents |
|---|---|
| `scripts/` | Deploy script and systemd unit templates |
| `config/` | Private `backend.env` and optional `deploy.conf` |
| `tools/`, `cache/` | Node, udocker, and build caches |
| `releases/` | Tagged app checkouts and frontend builds |
| `data/` | PostgreSQL files and credentials, plus the match journal |
| `logs/`, `run/` | Service logs and deployment state |

Scratch is a shared NFS mount. Its retention and backup policy are unverified.
Keep a copy of your configuration, database backups, and journal off scratch
if you need to recover them after storage loss.

#### One-time setup

On Dahj, create the deployment directories and copy an ARM64 Node 24
installation with Corepack to `tools/node/`. You can copy the contents of
an existing NVM version directory, including its `bin` and `lib` directories.

```bash
root="/u/scratch2/$USER/cs407-deploy"
install -d -m 700 "$root" "$root/scripts" "$root/config" "$root/tools/node"
```

Copy [the three deployment files](scripts/) from the repository into
`$root/scripts/` on Dahj and make `deploy-dahj.sh` executable. Put the backend
settings in `$root/config/backend.env` with mode `0600`. The script generates
the PostgreSQL password and connection URL and sets the match journal path.
The defaults are `http://10.168.32.155:13000` for the frontend,
`http://10.168.32.155:18080` for the backend, and `127.0.0.1:15432` for PostgreSQL.
Keep `FRONTEND_URL`, the Google OAuth callback, and cookie settings aligned
with the actual public origins. Set `BIND_HOST`, `FRONTEND_PORT`, `BACKEND_PORT`,
`POSTGRES_PORT`, `NEXT_PUBLIC_BACKEND_URL`, or `NODE_BIN` in
`$root/config/deploy.conf` to override the defaults before building.
For the Dahj hostname, use `FRONTEND_URL=http://dahj.cs.purdue.edu:13000`
in `backend.env` and `NEXT_PUBLIC_BACKEND_URL=http://dahj.cs.purdue.edu:18080`
in `deploy.conf`. Password sign-in uses the same hostname on both ports.
Google sign-in requires an authorized HTTPS callback.

#### Deploy or recover manually

```bash
/u/scratch2/"$USER"/cs407-deploy/scripts/deploy-dahj.sh
```

The script selects the highest stable, published `app/vX.Y.Z` GitHub Release.
It installs udocker, pulls the ARM64 images, builds Next.js, starts PostgreSQL,
applies migrations, and seeds topics, models, and ladders. It launches both app
services under the systemd user manager and waits for their HTTP checks.
Rerunning an already healthy release leaves the services running. On a release
upgrade, the script pulls the image, builds the frontend, and validates
`config/backend.env` with the new backend image before stopping the app
for migration, seeding, and restart. A failed upgrade can require operator
attention because the database may have advanced to a newer schema.
Changing `NEXT_PUBLIC_BACKEND_URL` builds a separate checkout and switches
the frontend to it, even when the release version stays the same.
Append `--prepare` to fetch the images and build the frontend without starting
or stopping services.

Stop any old manually started services using the deployment ports before
the first run. The API, web, and PostgreSQL service logs are in
`$root/logs/chickenfaight-*.log`.

#### Automatic release deployment

The user timer checks every five minutes for a published app release. The
release workflow publishes after CI and the backend image build pass. With
user lingering enabled, the timer also starts the app after Dahj reboots.
Check lingering with `loginctl show-user "$USER" -p Linger` and enable it with
`loginctl enable-linger "$USER"` if needed.

```bash
root="/u/scratch2/$USER/cs407-deploy"
install -d "$HOME/.config/systemd/user"
install -m 644 "$root"/scripts/chickenfaight-deploy.{service,timer} "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now chickenfaight-deploy.timer
```

| Action | Command on Dahj |
|---|---|
| Run the release check now | `systemctl --user start chickenfaight-deploy.service` |
| Check the timer | `systemctl --user list-timers chickenfaight-deploy.timer` |
| Check app services | `systemctl --user status chickenfaight-{api,web,postgres}.service` |
| Read the automatic deployment log | `tail -n 100 /u/scratch2/"$USER"/cs407-deploy/logs/deploy.log` |

### AWS EC2 with managed PostgreSQL

On a single EC2 host, use Docker Engine for the same backend image by digest and
build Next.js from the matching app tag. Choose the EC2 architecture supported
by that release. Use private RDS PostgreSQL and allow database ingress from the
app host's security group. Route the public HTTPS hostname through a reverse
proxy and keep the internal app ports private. Keep the result journal on
persistent storage that survives container replacement and plan its retention
if the instance is replaced.

Docker Compose is optional on EC2. It can configure restart policies and attach
the retained journal volume. If you containerize Next.js or the reverse proxy, you
can manage them in the same Compose project. Use one backend replica and stop
the old backend before starting its replacement. Keep RDS and secrets outside
the Compose file. The repository currently provides a backend Dockerfile.

### BILC distribution

Set the GitHub repository variable `BILC_SERVER_URL` to the production backend
HTTPS base URL before release; otherwise binaries default to localhost. From a
reviewed commit on `main` that passed CI:

```bash
python3 .github/scripts/release.py bilc minor
```

Use `major`, `minor`, or `patch` to bump the highest stable BILC tag on
`origin`. With no BILC tags, the script starts from `0.0.0`, so a first minor
bump publishes `bilc/v0.1.0`.

The BILC release workflow tests and publishes OS/architecture archives and
`checksums.txt` through GitHub Releases. Confirm the installer and backend
`/v1/bilc/releases/latest` resolve the intended compatible release. Coordinate the
minimum supported version with distribution so existing players can upgrade.
Raise `BILC_MIN_SUPPORTED_VERSION` only after the release it names is published:
`bilc update` refuses any release below it, as a stale or tampered "latest".
Every release is signed, and the workflow fails without the key. Once, before the
first signed release, make the key from `bilc/` and store it as the
`BILC_SIGNING_KEY` repository secret:

```bash
go run ./cmd/bilc-sign keygen -out key.txt   # prints the public key
gh secret set BILC_SIGNING_KEY < key.txt
```

Add the printed public key to `TrustedKeys` in `bilc/internal/update/manifest.go`
and merge that before tagging. Keep an offline backup of `key.txt` and delete the
working copy: a lost key means devices can't take updates past the release that
trusts its replacement, and a leaked one lets anyone sign BILC releases. Rotation
is in [BILC.md](bilc/BILC.md#updates), as is the installer and update contract.

## Rollout, shutdown, and operations

- Run the backend image as its non-root user with one Uvicorn worker (the image
  default). Supply its DB/secrets/volume at runtime. `/health` is a liveness check
  only: it returns healthy without checking DB, model availability, or journal
  backlog. Add external dependency/functional checks for operational readiness.
- Schedule maintenance and stop new traffic before replacing the sole backend;
  there is no matchmaking drain endpoint. Existing queue/socket state is not
  transferred and browser reconnect snapshots remain planned. Do not overlap old
  and new instances or let BILC reconnect to a second instance during shutdown.
- Ensure SIGTERM reaches Uvicorn. Configure a measured shutdown grace period that
  allows cancellation, journaling, and cleanup; test it under DB failure and
  in-flight generation/judging. Shutdown awaits match workers and voids unfinished
  matches without replacing already decided outcomes. Forced termination before
  journaling remains a loss boundary.
- Start the replacement with the same retained journal volume and correct DB.
  Check migration logs, replay progress, and a real match before reopening traffic.
- Keep the previous image/config and a rollback plan. Older code may not support
  new schemas or journal formats; restarting an older image is not a guaranteed
  DB rollback. Prefer a compatible forward fix or a rehearsed coordinated restore.
- Collect logs/alerts for crashes, model failures, DB errors, journal failures,
  disk exhaustion, and migration failures. Redact cookies, tokens, pairing codes,
  credentials, and private prompts. Restrict journal/backup access and establish
  retention and incident ownership. Secure the host, registry, database, and
  deployment credentials; keep dependencies and certificates maintained.

## Launch verification in the target environment

Passing CI is necessary but does not verify the chosen host/proxy/provider.
Use staging and disposable data for destructive failure tests, then add a staging
smoke job once those resources exist:

- Run the full checks in [TESTING.md](TESTING.md). CI covers backend/browser/BILC
  tests, production-image imports/non-root execution, and release gates; pytest
  deliberately does not run the production lifespan or migrate a production DB.
- Verify HTTPS/WSS, certificates, cookie Secure/HTTP-only/SameSite behavior,
  authenticated hard reloads, OAuth consent/callback, logout, and CORS/Origin
  rejection through the actual public URLs. Check docs endpoints are disabled.
- Complete a real two-player cloud match with the selected models; verify streamed
  plain text, verdict, history, Elo, rewards, daily challenge, and no leaked prompts.
- Check cancellation/requeue, duplicate tabs, missing players, model/provider
  failure, and both browser and BILC connections through proxy idle timeouts.
- Against disposable deployment data, test container startup/migrations, SIGTERM
  during joining/generation/judging/reporting, DB outage/recovery, disk-write
  failure, abrupt process kill, and container replacement retaining the volume.
  Verify recovery does not duplicate history, rewards, or Elo.
- Exercise released BILC archives on macOS/Linux/Windows: real OS credential
  storage, installed Ollama reuse/ownership/signals, pairing/revocation/update
  checks, and two physical machines on different networks. Local fake-server
  tests do not establish these platform behaviors.
- Test database/journal restoration and confirm monitoring catches a stalled
  recovery queue or unavailable provider before opening general access.
