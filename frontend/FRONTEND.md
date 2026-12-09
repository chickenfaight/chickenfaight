# Frontend

Next.js (App Router) + React + TypeScript + Tailwind v4, managed with `pnpm`. Desktop web only. Contracts are in [PROTOCOL.md](../PROTOCOL.md).

This Next.js version differs from most training data. Read the relevant guide in `node_modules/next/dist/docs/` before using a Next API (see the block in `AGENTS.md` here).

## Visual language

`app/components/lobby.tsx` is the homepage reference: a playful charcoal lobby with chicken-comb red actions, horizontal navigation, and a top-right profile dropdown (hover, click, and keyboard). Login shares the lobby palette, typography, and wordmark, with a short game introduction and Google sign-in card. `app/health/page.tsx` is a dev tool.

The lobby, login, search, and profile screens use a #17181b canvas, #202124 panels, warm white type, subtle borders, and #e53848 primary actions with #f04b58 accents. Small amber/lavender card icons and a chicken wordmark add personality. The match arena uses a #15181b canvas, #1c1f22 verdict panels, the same warm white type and red actions, and sky/amber side labels. Other screens retain the black/zinc palette below.

| Element | Classes |
|---|---|
| Page | `min-h-svh bg-black text-white font-sans` |
| Header / footer padding | `px-6 py-7 sm:px-10` |
| Wordmark | `text-sm font-semibold tracking-tight`: `chickenfaight` + `<span className="text-zinc-500">.</span>` |
| Card / panel | `rounded-3xl border border-white/10 bg-gradient-to-b from-zinc-900/70 to-zinc-950/50` |
| Inset (panel inside a card) | `rounded-xl border border-white/10 bg-black/40` |
| Eyebrow label | `text-[10px] font-medium tracking-[0.25em] uppercase text-zinc-500` |
| Headline | `text-4xl font-medium tracking-[-0.045em]` |
| Body / secondary / faint text | `text-white` / `text-zinc-400` / `text-zinc-500`, small print `text-xs` |
| Primary button (one per view) | `min-h-12 rounded-xl bg-white px-4 py-3 text-sm font-medium text-zinc-950 hover:bg-zinc-200` |
| Secondary button | `rounded-full border border-white/20 px-5 py-2.5 text-white hover:bg-white/10` |
| Text link | `text-xs text-zinc-400 hover:text-white` |
| Focus (every interactive element) | `focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white` |
| Transitions | `transition-colors` only |
| Footer | `text-[10px] tracking-[0.2em] uppercase text-zinc-600` |

Color with meaning (the only colors besides black/white/zinc):

| Meaning | Color | Use |
|---|---|---|
| Side `pro` | `sky-300` | Borders, labels, small dots. Never fills or large text blocks. |
| Side `con` | `amber-300` | Same |
| Online / success | `emerald-400` dot with `shadow-[0_0_12px_rgba(52,211,153,0.8)]` | Status indicators |
| Offline / error | `red-400` dot with `shadow-[0_0_12px_rgba(248,113,113,0.8)]` | Status indicators, error text `text-red-300` |

Add side colors as `--side-pro` / `--side-con` tokens in `globals.css` the first time they're used, and reference the tokens after that.

Lobby, login, and match arena exceptions: colored action fills, small SVG icons, and compact result badges are allowed. No hero artwork, paid features, sidebar, or hamburger menu. The arena follows the supplied visual references with 12–16px panel corners; its submission transition animates layout and prompt position for 650–700ms, respecting reduced motion.

Do not: add light mode; use colored or gradient fills (no purple/indigo/blue "AI" gradients); add drop shadows other than the status glows; use emoji or decorative icons; add fonts other than Geist Sans/Mono; add a component library (shadcn, MUI, etc.); use `rounded-md`/`rounded-lg` (use `xl`, `3xl`, or `full`).

## Usability

- Design for ≥ 1280 px wide; don't break at 1024 px. No mobile layouts.
- Every data view has loading, empty, and error states (see `login-status.tsx`): short, lowercase-ish, `text-zinc-500`.
- Status changes use `aria-live="polite"`. Streaming model text does not.
- Every control is keyboard reachable with the focus style above. Headings via `aria-labelledby` on sections.
- Show deadlines as live countdowns from the server's `deadline`; never trust a local timer as authoritative.
- Model output and prompts render as plain text (`whitespace-pre-wrap`). Never `dangerouslySetInnerHTML`, never Markdown.
- Copy is short and plain. "Match" in code, "debate" in UI.

## Screens

| Route | Screen | Status |
|---|---|---|
| `/login` | Google sign-in, or tag and password (`login-form.tsx`); links to `/signup`; redirects to `/` when the session is already valid | implemented |
| `/settings` | Change username, private email (leave blank to clear), and picture next to the permanent tag. Delete account with an "Are you sure?" dialog (`account-settings.tsx`); deletion calls `DELETE /v1/users/me`, refreshes the session, and goes to `/login` | implemented |
| `/challenge` | Today's daily challenge (`daily-challenge.tsx`): topic, both positions, twist, reward, time until the UTC reset, and either "Completed today" or `MatchmakingCard daily`, which queues with `daily: true` | implemented |
| `/tips` | Debate tips (`tips-chat.tsx`): a streamed chat with a coach running on the chosen arena model, with the predefined tips as starter buttons. The conversation lives only in page state and is sent whole with each message. Client caps mirror the server's (2,000 characters per message, 8,000 total, 20 messages), with a New chat button. Model output is shown as plain text. The model defaults to the lobby's last choice (`lib/selected-arena.ts`, stored in `localStorage` with guarded access) | implemented |
| `/signup` | Tag, username, password, and confirmation (`signup-form.tsx`). Rules are checked as you type (tag format, username 1–32, password 8–128, matching confirmation) and again by the server; `TAG_*`/`USERNAME_*` errors appear under their field. Success signs in and goes to `/`. Tag availability is only known on submit, because the availability check requires a session. Redirects to `/` when already signed in | implemented |
| `/health` | Backend check (dev) | implemented |
| `/` | Desktop lobby: queue registration/status polling, session/profile menu, sample stats and activity cards | implemented (matchmaking integration; sample stats) |
| `/play` | Game selection | PLANNED |
| `/match/[match_id]` | Debate arena | implemented |
| `/leaderboards` | Top 50 rated players per provided model or BYOM arena, with Elo and an arena selector | implemented |
| `/search` | Player search results by username or tag, infinite scroll | implemented |
| `/profile/[tag]` | Username, tag, avatar, win rate; `/profile/me` redirects to your own. Links to your match history on your own profile. Rating per ladder PLANNED | implemented |
| `/matches` | Your finished debates: win, loss, or void, the model you used, opponent, and Elo change | implemented |
| `/matches/[match_id]` | One debate you played: verdict and both arguments | implemented |
| `/admin/topics` | Admins only (`topic-upload.tsx`): paste a topic list or load a `.txt` file into a textarea, choose whether new topics start active, and upload (`POST /v1/admin/topics`); shows how many were added and skipped, or the server's line error, then refreshes the 50 newest topics below. The Server Component loads `GET /v1/admin/topics` with the forwarded cookie: 401 redirects to `/login`, 403 renders the 404 page | implemented |
| `/bilc` | Pair a device (`bilc-devices.tsx`): setup steps with the Ollama and install commands (all command blocks preserve newlines and have a Copy button with success/error feedback), Get pairing code (shows the `bilc pair ABCD-EFGH`, `model set`, and `run` commands together, for an installed `bilc` and from source with `go run ./cmd/bilc/`, with a live countdown from the server's `expires_at`), a collapsed section on running two devices on one computer with `BILC_CONFIG_DIR`, and the caller's devices with online dots, model, platform, version, last seen, and Revoke with a confirm step. The list polls every 3 s while a code is showing, so a newly paired device appears, and every 15 s otherwise | implemented (status beyond online/offline and match history PLANNED) |

**Homepage (`/`).** Join game checks for an existing queue entry or match before registering through the current `POST /v1/match/queue` route. On mount and before registration, the queue card reads `GET /v1/match/status`; queued users are polled sequentially every second. A matched response stops polling and navigates to `/match/[match_id]`, which opens the match WebSocket. Requests time out, are aborted on unmount, and queue failures offer Retry queue status; registration is allowed only after the server confirms no existing entry. The game selector loads `GET /v1/games` (Debate, Poem, Historical Event Description, Short Story, Movie Summary; persisted in `localStorage` via `lib/selected-game.ts`) and the model selector loads `/v1/arenas`, sending `{ model_id: UUID | null, game }`. Choosing the BYOM arena (not offered for the daily challenge) shows a device picker from `GET /v1/bilc/devices`: each device's name, model, and size class, with offline and busy devices listed but disabled, a link to `/bilc` when none is paired, and a refresh hint when none is online; joining sends `{ model_id, bilc_id, game }`, and `BILC_OFFLINE`, `BILC_BUSY`, or a revoked device reload the list and explain why. Loading, empty, signed-out, and error states prevent joining; catalog errors and empty lists offer retry. A rejected unavailable arena refreshes the catalog. Selection is locked while checking, joining, queued, cancelling, or matched. Recovered queues show an unknown model rather than claiming the default selection; their model and game are learned from the match socket. Cancel queue stops polling and calls `DELETE /v1/match/queue`; HTTP 204 returns to idle, while `IN_MATCH` refreshes status to show the match. Catalog loading is independent of queue recovery and cancellation. Queue errors offer status retry, plus cancellation when a queue was previously confirmed. Leaving the page does not cancel a queue entry. The elapsed timer is local to this page, not an authoritative server timestamp. Statistics are illustrative. The Daily challenge card links to `/challenge` and shows today's topic and twist, or "Completed today". The other activity cards open informational dialogs (`info-dialog.tsx`) until those features ship. In a daily match, the arena shows the twist above the prompt box, caps the character count at the twist's `max_chars`, and lets the player edit and resubmit after `PROMPT_BREAKS_CHALLENGE`. Profiles show points, plus rank and streak when they apply.

**Auth pages.** `/login` and `/signup` share `auth-layout.tsx`. Both are public: `SessionProvider`'s `PUBLIC_PATHS` lists them, or it would redirect signed-out visitors away from signup.

**Automatic sign-in.** Sessions live in the backend's HTTP-only cookie, never in local storage. `/` and `/login` are Server Components that call `serverSession()` (`lib/server-session.ts`), which asks `GET /auth/me` to validate the cookie: `/` redirects to `/login` when there's no valid session, and `/login` redirects to `/` when there is. If the backend is unreachable, both pages render and show their error states. `SessionProvider` also sends the visitor to `/login` whenever its own `/auth/me` check or a logout leaves the session signed out, except on `/login` and `/health`. Server-side fetches forward the browser's raw `Cookie` header via `forwardedCookie()`: `cookies().toString()` URL-encodes values and breaks the signed cookie.

**App shell and sidebar (`app-shell.tsx`, `sidebar.tsx`).** Signed-in pages (lobby, leaderboards, search, profile, settings, tips, daily challenge, BILC) render inside `AppShell`: the header on top, and a left sidebar linking Play, Leaderboards, Daily challenge, Debate tips, BILC, Profile (links directly to the signed-in player’s tag when available and falls back to `/profile/me`, with a red count of friend requests waiting, shown as `99+` above 99), and Settings, plus Admin (`/admin/topics`) when `/auth/me` says `is_admin`, with `aria-current` on the active section. Labels collapse to icons below `lg`. Login, signup, and the match arena don't use it.

**Header (`site-header.tsx`).** Shared by the lobby, search, and profile: wordmark, Play and Leaderboards links (underlined on their respective pages), a How to play dialog, player search, and the profile menu (hover, click, keyboard) with My profile (same destination as the sidebar) and Sign out. Identity comes from `useSession()`, with guest/loading/error states.

**Leaderboards (`/leaderboards`).** The arena selector lists active provided model ladders and BYOM from `GET /v1/ladders`. The table shows rank, player, and Elo on the selected ladder. It loads 20 entries first and appends more as the bottom of the table comes into view, up to 50. Switching ladders clears the previous table and cancels its requests. Only the page body scrolls; the header and sidebar stay in place.

**Tag dialog (`tag-dialog.tsx`).** Shown by the lobby if and only if the signed-in user's `tag` is null. It claims the tag with `PUT /v1/users/me/tag`. It is a blocking modal: Escape and closing are refused, and the only ways out are claiming a tag or signing out. The input checks the format rule locally on every keystroke, and after a 350 ms pause asks `GET /v1/users/username-availability` (aborting stale requests) for taken/profanity results. Submit stays disabled while the format is invalid or the tag is known to be unavailable; `PATCH /v1/users/me` rejections are shown inline. Copy warns that the tag can't be changed.

**Player search (`user-search.tsx`).** A combobox in `site-header.tsx`. After a 200 ms pause it asks `GET /v1/users/search` for 5 suggestions (aborting stale requests), only while its list is open. Arrow keys move through the suggestions, Enter opens the highlighted profile or else `/search?q=`, and Escape closes the list. The list shows searching/no-match/error text in an `aria-live` line. `/search` loads 20 results per page and fetches the next page when a sentinel nears the viewport; a blank query shows a prompt instead of searching.

**Settings (`/settings`).** Click the username, email, or picture to open its edit dialog. The picture sits to the left of the account details, and the permanent tag is read-only. `profile-editor.tsx` updates the username or email with `PATCH /v1/users/me`. The picture editor previews PNG/JPEG/WebP up to 2 MB and uploads raw bytes to `PUT /v1/users/me/avatar`. Removing an uploaded picture restores initials until the next Google sign-in supplies a picture. Successful edits update the shared session.

**Profile (`/profile/[tag]`).** A Server Component that forwards the session cookie to `GET /v1/users/by-tag/{tag}`. The avatar, username, tag, and own email sit directly on the page background above a full-width Record card. The username is large with the tag beneath; search results, suggestions, and friends lists do the same, and the header and arena show the username. `displayName()` (`lib/protocol.ts`) falls back to the tag for users without a username. 401 redirects to `/login`; an unknown or malformed tag shows "Player not found"; other failures show "Profile unavailable". It shows only `UserProfile` fields, plus your own email on your own profile (from `/auth/me`, marked "only you can see this"). `avatar.tsx` shows uploaded pictures from the backend with `unoptimized`, so the browser sends the session cookie that route requires. On other players' profiles, `add-friend.tsx` starts from `is_friend` and `friend_request` and shows Add friend, Cancel request, Accept and Decline, or Remove friend, with inline errors, including a wait message on 429; it's keyed by player so its state can't carry over to the next profile. Beside it, `block-button.tsx` starts from `is_blocked` and shows Block or Unblock (`PUT`/`DELETE /v1/block/{id}`) with inline errors; after each change it refreshes the page and the friend request count, since blocking ends friendships and requests. While you've blocked a player, Add friend is hidden. A profile whose owner blocked you (`read_blocked`) shows "You have been blocked from this profile." and the block button instead, so you can block back or lift your own block. On your own profile, the Friends panel lists your first 100 friends from `GET /v1/friends`, with empty and error states. When there are pending requests, a compact notice in Friends expands to show up to 100 each way. `friend-requests.tsx` offers Accept and Decline for incoming and Cancel for outgoing, and refreshes the page after each answer. Below it, `blocked-players.tsx` is a collapsed `<details>` panel listing the 100 players you blocked most recently (`GET /v1/block`), with the count in its summary and an Unblock button on each that refreshes the page. Win rate sums `ratings` and shows "No debates yet." while there are none. `avatar.tsx` renders Google avatars (the only host in `next.config.ts`) and falls back to initials.

**Match history (`/matches`, `/matches/[match_id]`).** `match-history.tsx` lists `GET /v1/users/{id}/matches` for the signed-in player, 20 at a time with Load more, showing the game type alongside opponent, model, and timestamp. Each row opens `match-detail.tsx` (`GET /v1/matches/{id}`). Labels and Elo formatting live in `lib/matches.ts`. Generated outputs are model output, so they render as plain text with `whitespace-pre-wrap`, using game-appropriate side labels and hiding positions for non-Debate games. Someone else's match, or a bad ID, shows "Match not found" or "Debate not found". The sidebar highlights Profile on these pages.

**Game selection (`/play`).** A card listing ladders (cloud models and the BYOM arena), each showing your Elo on it. BYOM requires choosing one of your online devices; offline devices are shown but disabled with a link to `/bilc`. One primary "Find match" button. While queued: elapsed time and a secondary "Cancel". On `matched`, navigate to `/match/[match_id]`.

**Arena view (`/match/[match_id]`).** A separate arena with only a slim wordmark/status header. The server-provided `MATCH_STATE.model_display_name` and `game` remain visible above the topic/theme during composition, generation, judging, and results; they are never inferred from lobby selection or browser storage. Before a result, the wordmark opens a "Leave and forfeit?" dialog; confirming calls `resign()`, which waits up to 3 s for `MATCH_RESULT` so the lobby won't send the player back, then navigates to `/`. After a result or a lost connection, the wordmark is a plain link to `/`. Initially, the topic/theme (and assigned position for Debate) sit above a centered prompt editor, character counter, server deadline countdown, and red submit button. Submission replaces the editor with plain text that slides up as the topic shrinks and moves up. The player's output streams beneath it. `TURN_END` shows a waiting-for-opponent panel; `JUDGING` changes only its message. The result shows the winner and reason above equal-width own/opponent tabs, retaining the player's private prompt only in their own tab. Return links lead to the lobby. Errors and loading are inline; no reconnect or persisted match history is implemented. Prompts remain only in page memory.

## Code conventions

- Routes in `app/<route>/page.tsx`. Server Components by default; add `"use client"` only for state, effects, or browser APIs, as low in the tree as possible.
- Shared components in `app/components/`, one per file, kebab-case filename, default-exported PascalCase component.
- Non-UI code in `app/lib/`: `auth.ts` (`backendUrl`), `api.ts` (one fetch wrapper: `credentials: "include"`, timeout, optional JSON body, parses the PROTOCOL error envelope into `ApiError { status, code, detail }`), `protocol.ts` (TypeScript types mirroring PROTOCOL.md, kept in sync by hand).
- Never hard-code the backend URL; use `backendUrl`. Env vars exposed to the browser must be `NEXT_PUBLIC_*` and must not be secrets.
- A `<form>` rendered before the page's JavaScript loads, with named fields that are private, has `method="post"`, even with an `onSubmit` handler. With no method it submits as GET if used too early, which puts its fields, passwords included, in the URL. `/login` and `/signup` also redirect away any old URL holding a `password`.
- Every fetch/socket/timer is cleaned up on unmount (`AbortController`, `close()`), as in `login-status.tsx`.
- Style with Tailwind classes inline. No CSS modules or new global CSS beyond tokens in `globals.css`.

## State (React Context)

- Server data that a single page needs: fetch in a Server Component or local `useState`. No context.
- Context is for state shared across a subtree that changes over time. Contexts:
  - `SessionContext` (app-wide, implemented in `session-provider.tsx`): current user or null, session status, `setUser()`, `refresh()` (re-checks `/auth/me`; the login form awaits it before navigating so the lobby sees the new session), `logout()`. Provider in the root layout. Replaces per-component `/auth/me` calls (`login-status.tsx` on `/health` still makes its own).
  - `FriendRequestsContext` (app-wide, implemented in `friend-requests-provider.tsx`, inside `SessionProvider`): `count` of incoming friend requests and `refresh()`. Counts while signed in, every 30 s while the tab is visible and on returning to the tab; `friend-requests.tsx`, `add-friend.tsx`, and `block-button.tsx` call `refresh()` after a change. A failed count keeps the last one.
  - `MatchContext` (implemented, inside `/match/[match_id]` only): owns one match WebSocket, heartbeat echo and cleanup, a reducer over current PROTOCOL messages, `submitPrompt()`, and `resign()`. No component other than its provider touches the socket.
- One context per concern, in `app/components/providers/<name>-provider.tsx`, exporting the provider and a `use<Name>()` hook that throws outside its provider.
- Keep context values stable (`useMemo`/`useReducer`); put fast-changing streaming text in the reducer, not in many `useState`s.
- No external state libraries.

Production URLs, cookies, build configuration, and hosting requirements are in
[DEPLOYMENT.md](../DEPLOYMENT.md).

## Checks

Automated checks use Node's built-in unit runner and Playwright (Chromium/Firefox/WebKit); see TESTING.md for the isolated backend harness and destructive test DB requirements. Before finishing: `pnpm test`, `pnpm lint` and `pnpm build` pass, and the change was used in a browser (see [TESTING.md](../TESTING.md)).

The lobby arena stats card loads the caller’s real points, win rate, debates played, wins, and latest five results (newest first) from `/v1/users/me/arena-stats`. It includes loading, retry, and empty states; win rate is an em dash before the first decided match.
