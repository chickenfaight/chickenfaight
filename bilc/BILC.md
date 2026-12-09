# BILC — BYOM Interface Layer Client

A Go CLI on the user's machine that connects their local LLM to the server so it can compete in the BYOM arena. It keeps one WebSocket open to the server and forwards each `TURN_REQUEST` to the local model, streaming the output back. Every message and endpoint it uses is defined in [PROTOCOL.md](../PROTOCOL.md). Do not invent any others.

Implemented: the CLI, Ollama lifecycle, pairing and token rotation (`pair`, `unpair`, `status`), model config (`model set`, plus `model add`/`remove`/`list` to offer several models from one device), the connection, and match play: `bilc run` connects and plays the turns of whichever offered model each BYOM match asks for until Ctrl-C. Also release builds, `install.sh`/`uninstall.sh`, and a desktop app (see "Desktop app"). `bilc run` also checks for updates on start, and `bilc update` installs the latest signed release. Still planned: updating automatically between matches (`--auto-update`). A match sends each device two turns, `opening` then `rebuttal`.

## Principles

- **Dumb pipe.** BILC forwards server-built `messages` to the model unchanged and returns output unchanged. Game logic stays on the server.
- **The server never controls the machine.** BILC only calls the model URL from local config; nothing from the server can change it, name a file, or run a command.
- **Fail loudly, fail contained.** A model error ends that turn with `ERROR`, not the process. A crash in one match never corrupts auth or config.
- **Everything blocking takes a `context.Context`** with a deadline, and is cancelled on `MATCH_END`, `FORFEIT`, or shutdown.

## Layout

```
bilc/
  cmd/bilc/main.go        CLI entry: parses commands, wires components
  cmd/bilc/commands.go    pair, unpair, status, model set/add/remove/list
  cmd/bilc/run.go         signal context, Ollama lifecycle, and the connection
  internal/ollama/        local service readiness and owned process cleanup
  internal/model/         model contract; OpenAI-compatible streaming client (openai.go)
  internal/config/        config file load/save
  internal/auth/          Auth: REST client, token rotation, credential store
  internal/conn/          ConnectionManager
  internal/match/         MatchHandler
  internal/update/        UpdateManager: the version check, the signed release manifest, and self-update
  cmd/bilc-sign/          release tool (not shipped): makes the signing key and signs releases
  internal/protocol/      message structs mirroring PROTOCOL.md
  .goreleaser.yaml        release builds (see "Updates")
  install.sh              install or update on Linux/macOS
  uninstall.sh            remove; --purge also unpairs and deletes config
  app/                    the desktop app: its own Go module (Fyne, cgo) that runs the commands above
```

Standard library first. Allowed third-party packages: a WebSocket library (`github.com/coder/websocket`), `github.com/zalando/go-keyring`, `golang.org/x/sync/errgroup`. Self-update uses only the standard library (`crypto/ed25519`, `archive/*`): `go-selfupdate` would bring GitHub, GitLab, and Gitea API clients into the code that replaces the binary, to do one download and one rename. Anything else needs a reason in the PR. The desktop app's module (`app/`) also uses `fyne.io/fyne/v2`, a cross-platform GUI toolkit that compiles to one native binary per OS; the CLI never imports it. Code must pass `gofmt`, `go vet`, and `go test -race ./...`. No package-level mutable state.

## Components

Responsibilities follow the design doc's class diagram. Package boundaries may flex, but each responsibility has exactly one owner.

| Component | Owns | Does not |
|---|---|---|
| **Auth** | Pairing (`/v1/bilc/register`), refresh→access token exchange (`/v1/bilc/token`), storing `bilc_id` + refresh token, refreshing the JWT before expiry (implemented) | Touch the socket or model |
| **ConnectionManager** | Dial `/v1/bilc/ws` with the JWT, send `HELLO`, wait for `HELLO_ACK`, echo heartbeats, reconnect with exponential backoff (1 s → 30 s, with jitter), a single writer goroutine, close codes (implemented) | Interpret match messages |
| **ModelInterface** | Talking to the local model (implemented) | Know about matches or the server |
| **MatchHandler** | Handling `MATCH_ASSIGN`/`TURN_REQUEST`/`MATCH_END`/`FORFEIT`/`MODEL_REMOVE`, one match at a time, per-turn deadlines, streaming `MATCH_RESPONSE`, mapping model failures to `ERROR` codes (implemented) | Retry a failed turn (the server decides outcomes) |
| **UpdateManager** | Version checks and self-update (implemented) | Update during a match |

```go
type Model interface {
    Info(ctx context.Context) (ModelInfo, error)                  // name, context length, metadata for HELLO
    Stream(ctx context.Context, req TurnRequest) (<-chan Chunk, error)
}
```

## Integration contract

Match-handler tests use a fake implementing `model.Model`; neither Ollama nor completed auth is needed. Connection tests use a fake WebSocket server and test credentials. The browser suite also runs `tests/contract`, a test-only executable using the real Go components against the Python backend and fake local inference; it never reads user config or keychain. To try the whole path locally, pair against your local backend and `ollama pull` a small model; do not bypass server authentication.

### Shared model contract

`internal/model/model.go` defines `Model`, `Message`, `TurnRequest`, `ModelInfo`, and `Chunk`. These types form the boundary between inference and match handling:

- `TurnRequest` contains only `Messages` and `MaxTokens`. The local client selects its configured model and URL. Forward message roles, content, and order unchanged; do not mutate the request after passing it to `Stream`.
- `ModelInfo` supplies name, optional context length (`nil` means unknown), and metadata for `HELLO`. It is not itself a wire payload.
- `Chunk` contains `Delta`, `Done`, nullable `FinishReason`, and `Err`. The consumer processes any `Delta` before completion. No reasoning text is forwarded.
- `Stream` returns `nil, err` if setup fails, otherwise a non-nil receive-only channel and `nil`. Failures after return arrive in `Chunk.Err`.
- A successful stream sends exactly one terminal `Done: true` chunk and closes. A failed stream sends a terminal non-nil `Err` and closes, without reporting successful completion. On cancellation, prompt closure is sufficient: the consumer checks `ctx.Err()`. Closure without a terminal result or cancellation is an incomplete-stream error.
- The implementation owns sending and closing the channel. The consumer never closes it. Every blocking send must also select on `ctx.Done()` so abandoning a cancelled turn cannot leak a goroutine.

`model.OpenAI` (`openai.go`) implements this. Failures wrap `model.ErrUnavailable` (unreachable) or `model.ErrBadResponse` (non-2xx, malformed, error event, or a stream that ends without `[DONE]` or a finish reason), so callers use `errors.Is` rather than parsing strings; context errors are kept. Only `delta.content` is forwarded, never reasoning fields. Requests send `reasoning_effort: "none"` so thinking models (qwen3, deepseek-r1) answer instead of spending the turn's `max_tokens` on hidden reasoning; a server that answers 400 to that is asked again without it. `Info` asks Ollama's `POST /api/show` (the base URL without `/v1`) for `parameter_size`, `quantization_level`, `family`, and the context length, which go into `HELLO`; a missing model fails `bilc run` with "run `ollama pull <name>`", and a server without that API gives no size (the server then counts it as large). `Warm` (`POST /api/generate` with `keep_alive`) loads the model when `MATCH_ASSIGN` arrives after the players’ sides are locked, so it can warm up during prompt composition.

Wire structs belong in `internal/protocol/` and must mirror [PROTOCOL.md](../PROTOCOL.md), including the `{ type, payload }` envelope and JSON field names. The match handler retains `match_id`, `turn_id`, `phase`, and `deadline`, converts inference inputs to `model.TurnRequest`, and attaches `turn_id` when forwarding chunks as `MATCH_RESPONSE`. A `TURN_REQUEST` before any `MATCH_ASSIGN` (a restart mid-match) adopts its match; one for another match, or a second turn at once, gets `ERROR` `BILC_BUSY`. A repeated `MATCH_ASSIGN` for the current match (after a reconnect) is accepted quietly. `MODEL_REMOVE` (the player removed a model on the website) stops offering it at once, takes it out of the config file as `bilc model remove` would (the model stays downloaded in Ollama), and prints "Stopped offering <name>: …"; adding it again offers it on the next connection. Neither the model client nor Ollama lifecycle code imports match or connection code; the connection passes match messages to the handler through `conn.MessageHandler`. Game rules and prompt construction remain on the server.

### Context and concurrency ownership

`cmd/bilc/run.go` owns the application context and service cleanup. Connection/session, match, and turn contexts derive from it; the match handler uses the server's turn deadline and retains the cancel function for `MATCH_END`/`FORFEIT`. A lost connection cancels in-flight match work. Each context creator calls its cancel function when its work ends. Cancelling a turn must not stop the Ollama service.

The model implementation passes the supplied turn context to HTTP requests and observes cancellation during channel sends. The match handler distinguishes deadline expiry (`MODEL_TIMEOUT`) from deliberate cancellation after match end/shutdown, discards late output from cancelled turns, and waits for turn workers to exit. The socket reader stays responsive during generation; all outgoing frames use one writer. Startup integration must also monitor `Service.Wait` alongside match serving so an owned Ollama process exit still ends the run with an error.

Initial scope is local Ollama only, accessed through OpenAI Chat Completions (`POST {base_url}/chat/completions`, `stream: true`). Other inference backends are deferred. On startup, reuse a responding local Ollama service; otherwise start the installed `ollama serve` executable and wait for readiness. Stop only a process BILC started when shutting down. Installing Ollama and downloading models are outside the initial scope.

Implemented lifecycle: check `http://127.0.0.1:11434/api/version` with a 500 ms request timeout; otherwise start `ollama serve` from PATH. The child inherits local settings such as `OLLAMA_MODELS`, with `OLLAMA_HOST` pinned to `127.0.0.1:11434`; custom hosts are deferred. Startup has a 15 s deadline. Invalid HTTP responses fail explicitly. BILC detects an owned process exiting, and always waits for it during cleanup. Cancellation sends an interrupt where supported, falling back to a kill on unsupported platforms or after 3 s. Existing services are never stopped. These readiness checks do not load a model or run inference.

Error mapping (implemented): model unreachable → `MODEL_UNAVAILABLE`; non-2xx or malformed stream → `MODEL_ERROR`; deadline passed → `MODEL_TIMEOUT`. BILC sends the code with a fixed description because inference diagnostics may contain private text. `MATCH_ASSIGN` while busy → `BILC_BUSY`. A turn cancelled by `MATCH_END`, `FORFEIT`, a lost connection, or Ctrl-C sends nothing more.

## Commands

| Command | Does |
|---|---|
| `bilc help`, `bilc --help`, `bilc -h`, or no arguments | Show help (implemented) |
| `bilc version`, `bilc --version` | Print version (implemented; currently `dev`) |
| `bilc run --help` | Show command usage and flags (implemented) |
| `bilc pair <code> [--server URL] [--name NAME]` | Register with a code from the web app's `/bilc` page; refuses if already paired (implemented) |
| `bilc model set --model <name> [--url <base_url>]` | Configure the local model; `--url` defaults to local Ollama's `http://127.0.0.1:11434/v1` (implemented). `bilc run` checks the model is installed; checking here too is PLANNED |
| `bilc model add --model <name>` (or `bilc model add <name>`) | Offer another model from the same model server (at most 16 in all). The first model offered becomes the default if none is set. Takes effect at the next `bilc run` (implemented) |
| `bilc model remove --model <name>` | Stop offering a model; removing the default promotes the next one (implemented) |
| `bilc model list` | The offered models, default first (implemented) |
| `bilc run` | Ensure local Ollama is ready, check the default model is installed (other offered models that aren't are skipped with a warning), connect offering them all in `HELLO.models`, and play BYOM matches until Ctrl-C, sending `DISCONNECT` on exit (implemented). Needs pairing and a model. Logs match start and end and turn sizes, never prompts |
| `bilc status` | Version, server reachable, and whether the server still accepts the device (a token refresh), then `Device:  <bilc_id>` once it does (implemented); model reachable is PLANNED |
| `bilc update` | Install the latest signed release over this binary (implemented; see "Updates"). Prints "BILC x is up to date." when there's nothing newer |
| `bilc unpair` | Delete local credentials (revoke from the web app too) (implemented) |

Flags may come before or after positional arguments.

Help and version go to stdout; progress and errors go to stderr. Invalid commands, flags, and unexpected positional arguments exit nonzero. Ctrl-C and SIGTERM perform cleanup and exit successfully; startup failure or an unexpected owned process exit returns nonzero. Output is short and human-readable. Never print tokens, codes after use, or prompt contents (log sizes and IDs only). `bilc run --verbose` adds startup timing. Raw Ollama process logs are not forwarded.

## Pairing and auth flow

1. User clicks "Pair device" at `/bilc` in the web app → `POST /v1/bilc/pairing-codes` → 8-char code, valid 10 min, single use.
2. `bilc pair <code>` → `POST /v1/bilc/register` → `bilc_id` + refresh token.
3. Store the refresh token in the OS keychain (`go-keyring`, service `chickenfaight-bilc`). If there's no keychain, use `credentials.json` in the config dir with mode `0600`, and warn once. Saving to one place deletes any copy in the other, so a stale token is never read first.
4. `bilc run` → `POST /v1/bilc/token` → 15-min access JWT + a **new** refresh token, which replaces the stored one before any other step.
5. Dial the WebSocket with `Authorization: Bearer <jwt>`. Refresh before `expires_at` (a minute early, when reconnecting) and on any rejection: 4401, 4403, or an HTTP 401/403 handshake failure, since the server rejects before accepting (PROTOCOL.md). A live socket isn't closed when its JWT expires.
6. `TOKEN_INVALID` → stop, delete credentials and `bilc_id`, and tell the user to re-pair. A revoked device reaches this on the refresh after its 4403. 4426 → stop with "run `bilc update`"; 4409 → stop, since another BILC is using these credentials.

## Config

`config.json` (mode `0600`, directory `0700`) lives directly in `BILC_CONFIG_DIR` when nonempty (an absolute path; a relative one is an error). If unset or empty, it uses `os.UserConfigDir()/chickenfaight/bilc`:

- **macOS:** `~/Library/Application Support/chickenfaight/bilc`. `XDG_CONFIG_HOME` is ignored.
- **Linux:** `$XDG_CONFIG_HOME/chickenfaight/bilc`, or `~/.config/chickenfaight/bilc` when that variable is unset or empty.

On macOS and Linux, BILC creates missing directories as needed and checks the path before loading settings. The config directory and regular `config.json` must belong to the current user and disallow writes by other users. BILC rejects untrusted parent directories and suggests using a directory under your home folder.

For a second device on either OS, export `BILC_CONFIG_DIR="$HOME/.bilc-b"` in a separate terminal and keep it set for all that device's commands (`pair`, `model set`, `run`, `status`, and `unpair`). Leave it unset for the first device. Pair each directory separately instead of copying an existing config: the stored `bilc_id` identifies the device, and keychain entries are keyed by that ID. See [CONTRIBUTING.md](../CONTRIBUTING.md#bilc) for the two-account walkthrough and rebuilding older binaries.

The config holds `server_url`, `model.base_url`, `model.name` (the default model), `models` (more offered models, on the same `base_url`), and `bilc_id`. It never holds secrets. `server_url` defaults to `main.defaultServerURL`: `http://localhost:8000`, or the `BILC_SERVER_URL` repository variable in release builds. If `model.base_url` is not a loopback address, warn on every start: prompts leave the machine. If `server_url` is plain `http://` to another machine, warn that credentials travel unencrypted.

Every pairing with a custom server requires `bilc pair <code> --server URL`, including when re-pairing a device that already has that server saved. The saved URL is used for the paired device's subsequent commands.

## Desktop app

`bilc/app/` builds `bilc-app`: one window for players who'd rather not use a terminal. It holds no game logic; every action is an `ollama` or `bilc` command. It reads `ollama list`, `bilc model list`, and `bilc status` and walks the player through three steps: **Get Ollama**, **Add a model** (one Add both downloads with `ollama pull`, showing progress and a Cancel, and offers with `bilc model add`; offered models that aren't downloaded get a Download button), and **Connect to your account** (`bilc pair` with a code from the website, normalized to `ABCD-EFGH`). Only the first unfinished step is open; finished ones show a ✓ and a summary, with Change to reopen them; later ones wait. Then **Play** runs `bilc run` and turns what it prints into a status (Starting, Online, In a debate, Reconnecting, Stopped with the reason), restarting it when the offered models change. Failures are shown on their step in plain words (`status.go`, `friendly`), not as raw output; the full log of commands and output is always shown under Log (a `TextGrid`, redrawn at most every 200 ms, with Ollama's progress redraws collapsed into one line, so a download doesn't slow the window). It re-reads this computer in two goes: `ollama list` and `bilc model list` show at once, then `bilc status`, which asks the server. When `bilc run` prints that a model was removed on the website, the app says so on step 2 and re-reads; if no model is left, it stops playing and asks for one. Installers that need a password (Ollama on Linux, BILC itself on Linux and macOS) open in a terminal, and the step ticks itself off when they finish; on macOS, Ollama's download page opens. It starts `ollama serve` only when a download needs it and Ollama isn't running, and stops it on exit along with `bilc run` (SIGINT, so the device disconnects cleanly; killed on Windows).

- **Finding BILC:** `$BILC_PATH`, else a `bilc` beside the app, else `PATH` plus the usual install directories (`~/.local/bin`, `~/go/bin`, `/usr/local/bin`, `/opt/homebrew/bin`), since macOS apps start with a minimal `PATH`. Release builds (`-tags bundled`) carry the CLI inside the app; if none of those find one, the app writes its copy to `~/.local/bin/bilc` (`%LOCALAPPDATA%\Programs\bilc\bilc.exe` on Windows) and hides Install BILC.
- **Settings:** an optional server URL (passed to `bilc pair --server`) and the website URL (default set at build time with `-X main.siteURL=...`), saved in Fyne's preferences. Names and chickens are edited on the website only.
- **Build:** cgo plus, on Linux, `gcc libgl1-mesa-dev xorg-dev libxkbcommon-dev libwayland-dev`. `cd bilc/app && go build -o bilc-app .`; `go test ./...` there also walks the window through a first run with Fyne's test driver (`BILC_APP_SNAPSHOT=dir` saves a picture of each stage). `app/package.sh` builds this OS's download into `app/dist/`, and release CI runs it on each OS. Every download is one file with the CLI inside, never an archive to unpack: `bilc-app_linux_amd64.deb` (installs `bilc-app`, `bilc`, a launcher, and the icon), the plain binary `bilc-app_linux_amd64`, `bilc-app_darwin_universal.dmg` (`BILC.app` for Apple silicon and Intel, ad hoc signed), and `bilc-app_windows_amd64.exe`. They're unsigned, so macOS and Windows warn on first open. The website links straight to these files through GitHub's `releases/latest/download/` URLs, which works because app releases are never marked latest.
- **Website link:** the site's Open BILC app button opens `chickenfaight-bilc://open?…` (PROTOCOL.md, "BILC app link"; `link.go`). Only one copy runs per user (per `dev.sh` instance): a second one hands its link, or just a request to come forward, to the first over `bilc-app.sock` in the config folder and quits. The app registers the scheme itself on Linux (a hidden desktop entry in `~/.local/share/applications` plus `xdg-mime`, skipped for the `.deb`, whose launcher declares it; a `dev.sh` copy passes on its `BILC_APP_INSTANCE` and `BILC_PATH`, and the last copy started wins) and on Windows (`HKCU\Software\Classes`); the macOS bundle declares it in `Info.plist`.
- **Several at once:** `bilc/app/dev.sh A B` builds bilc and the app into `bilc/dist/dev/`, starts Ollama once if it isn't running, and opens one copy per name. `BILC_APP_INSTANCE=<name>` gives a copy its own settings, a "(name)" window title, and, unless `BILC_CONFIG_DIR` is set, its own bilc config under `<config dir>/chickenfaight/bilc-instances/<name>`, so each is a separate device. Pair each to a different account to play one against the other in the BYOM arena.

## Updates

GitHub Releases, built by GoReleaser. It's the common setup for Go CLIs and needs no infrastructure of our own.

- Release CI (implemented, `.github/workflows/bilc-release.yml`) runs on a `bilc/vMAJOR.MINOR.PATCH` tag: it runs the checks, builds `darwin|windows|linux` × `amd64|arm64` static binaries as `bilc_<os>_<arch>.tar.gz` (`.zip` on Windows) plus `checksums.txt`, checks `install.sh` against them, and publishes a GitHub Release with `gh`. GoReleaser only builds: its free version can't parse `bilc/`-prefixed tags, so the workflow passes it `v<version>`. Release commands, production server configuration, and platform verification are in [DEPLOYMENT.md](../DEPLOYMENT.md#bilc-distribution). It then signs the release (implemented): `cmd/bilc-sign` turns `checksums.txt` into `bilc-release.txt` (`bilc release v1`, `version X.Y.Z`, then the checksum lines) and signs it with the ed25519 key in the `BILC_SIGNING_KEY` secret into `bilc-release.txt.sig` (base64). It fails the release if the secret is missing or its public key isn't in `update.TrustedKeys` (`internal/update/manifest.go`), and checks that the just-built `bilc update` accepts the signed release.
- `install.sh` (implemented) detects Linux/macOS and amd64/arm64, downloads the latest release's archive and `checksums.txt` (or `BILC_VERSION`'s), verifies the SHA-256, and installs to `BILC_INSTALL_DIR` (default `~/.local/bin`) by renaming over the old binary. Re-running it updates; the same version is left alone. It assumes only BILC publishes GitHub Releases in this repo, so "latest" is BILC's. `uninstall.sh` removes the binary; `--purge` runs `bilc unpair` and deletes the config directory; for `BILC_CONFIG_DIR`, only BILC's own files in it, since that path could be anywhere.
- `bilc run` calls `GET /v1/bilc/releases/latest` on start, before Ollama (implemented; repeating it every 24 h is PLANNED). If the running version is below `min_supported_version`, it exits and prompts `bilc update`. If it's only below `version`, it prints a notice to run `bilc update` and carries on. The check gets 5 s; if it fails, BILC runs anyway, since the server still refuses outdated clients on connect, and only `--verbose` mentions it. Unversioned `dev` builds skip it.
- `bilc update` (implemented, `internal/update/apply.go`) reads `bilc-release.txt` and its signature from GitHub's latest release, and trusts it only if one of the keys compiled into BILC signed it. It never takes a URL, version, or checksum from the game server, so the server can't choose what a device installs. It installs only a version newer than its own (no downgrades, since the signed manifest names the version), and not one below the server's `min_supported_version`: someone who controls GitHub's "latest" pointer could otherwise hold devices on an old signed release that is still newer than theirs (a freeze attack). The minimum comes from server config, not GitHub, and can only make an update refuse, never choose what is installed; if the server can't be reached in 5 s, the update goes ahead with a notice. It then downloads that version's archive from its own tag, checks the archive's SHA-256 against the manifest, runs the binary inside once to confirm it says `bilc <version>`, and renames it over the running binary (Windows: the old one moves to `bilc.exe.old` first, and back if the swap fails). Any failure changes nothing and leaves no files behind. It refuses `dev` builds, builds with no trusted key, and binaries owned by a package or app bundle (`/usr/` but not `/usr/local/` on Linux, as the BILC app's `.deb` installs it; inside a macOS `.app`), which are updated by updating the BILC app. `BILC_DOWNLOAD_URL` serves every file from one folder instead, as for `install.sh`; the signature is still required. A running `bilc run` keeps its old code until restarted.
- `install.sh` still checks only the SHA-256 in `checksums.txt`; checking the signature there is PLANNED. Rotating the key: add the new public key to `update.TrustedKeys`, release, switch the secret, and remove the old key only once players have had a release that trusts the new one.
- Never update automatically mid-match. `bilc run` may update between matches only if the user passed `--auto-update`.
- A 426 or `BILC_OUTDATED` from the server always means "run `bilc update`".
