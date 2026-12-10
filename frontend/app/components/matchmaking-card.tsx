"use client";

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { api, ApiError } from "../lib/api";
import { appLink } from "../lib/bilc-app";
import { DEFAULT_GAME, parseArenas, parseBilcDevices, parseEndpoints, parseGames, parsePairingCode, SIZE_CLASS_LABELS, type Arena, type BilcDevice, type GameOption, type ModelEndpoint } from "../lib/protocol";
import { preferredArena, savedArena, saveSelectedArena } from "../lib/selected-arena";
import { preferredGame, saveSelectedGame } from "../lib/selected-game";
import { AppDownloadLink } from "./app-download";
import Button, { buttonClass } from "./button";
import DropdownSelect, { type DropdownGroup } from "./dropdown-select";
import ModelPicker from "./model-picker";
import { queueName, showQueueIndicator, useQueue } from "./providers/queue-provider";
import { useSocial } from "./providers/social-provider";
import { QueueElapsed, QueueSearchRing, useAsyncOffer } from "./queue-status-indicator";

// `daily` joins today's daily-challenge queue for the chosen model instead of a regular match.
// A device's choices on Play: each model it offers, or the device itself before it reports any.
function deviceSources(device: BilcDevice): string[] {
  return device.models.length > 0 ? device.models.map(model => `model:${model.id}`) : [`device:${device.id}`];
}

function ownModelGroups(devices: BilcDevice[], endpoints: ModelEndpoint[]): DropdownGroup[] {
  const deviceOptions = devices.flatMap(device => {
    const disabled = device.status !== "idle";
    const status = disabled ? ` · ${device.status}` : "";
    if (!device.models.length) return [{
      value: `device:${device.id}`,
      label: device.name,
      detail: [device.model_name ?? "No model yet", device.size_class && SIZE_CLASS_LABELS[device.size_class]].filter(Boolean).join(" · ") + status,
      disabled,
    }];
    return device.models.map(model => ({
      value: `model:${model.id}`,
      label: model.name,
      detail: [model.name !== model.local_name && model.local_name, device.name, SIZE_CLASS_LABELS[model.size_class]].filter(Boolean).join(" · ") + status,
      disabled,
    }));
  });
  const endpointOptions = endpoints.map(endpoint => ({
    value: `endpoint:${endpoint.id}`,
    label: endpoint.name,
    detail: endpoint.model + (endpoint.last_test_ok === false ? " · Last check failed" : ""),
  }));
  return [{ label: "Devices (BILC)", options: deviceOptions }, { label: "API endpoints", options: endpointOptions }]
    .filter(group => group.options.length);
}

export default function MatchmakingCard({ daily = false, onChallengeDone }: { daily?: boolean; onChallengeDone?: () => void }) {
  const queueState = useQueue();
  const { phase, queue, error, join, cancel, retry, posting, postChallenge } = queueState;
  const { lobby: customLobby } = useSocial();
  const lobbyNoticeId = useId();
  const asyncOffer = useAsyncOffer(queue) && phase === "queued";
  const [arenas, setArenas] = useState<Arena[]>([]);
  const [catalogPhase, setCatalogPhase] = useState<"loading" | "ready" | "error" | "signed-out">("loading");
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [games, setGames] = useState<GameOption[]>([]);
  const [gamesPhase, setGamesPhase] = useState<"loading" | "ready" | "error" | "signed-out">(daily ? "ready" : "loading");
  const [gamesAttempt, setGamesAttempt] = useState(0);
  const [selectedGame, setSelectedGame] = useState(DEFAULT_GAME);
  // The BYOM arena plays with one of the player's own BILC devices or saved API endpoints. The
  // chosen source is "model:<id>" (one model on a device), "device:<id>" (a device that hasn't
  // reported its models), or "endpoint:<id>".
  const [devices, setDevices] = useState<BilcDevice[] | null>(null);
  const [endpoints, setEndpoints] = useState<ModelEndpoint[] | null>(null);
  const [devicesError, setDevicesError] = useState(false);
  const [devicesAttempt, setDevicesAttempt] = useState(0);
  const [deviceId, setDeviceId] = useState("");
  // Open BILC app: idle, getting a pairing code, link sent (it may do nothing if the app isn't installed), or failed.
  const [appOpen, setAppOpen] = useState<"idle" | "opening" | "sent" | "error">("idle");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const list = parseArenas(await api("/v1/arenas", controller.signal));
        if (controller.signal.aborted) return;
        if (!daily && list.some(arena => arena.kind === "provided")) list.unshift({ id: "quick", display_name: "Quick Queue", kind: "provided" });
        setArenas(list);
        setSelectedId(previous => {
          const remembered = previous || savedArena();
          return !daily && list.some(arena => arena.id === remembered) ? remembered! : preferredArena(list, previous);
        });
        setCatalogPhase("ready");
      } catch (err) {
        if (controller.signal.aborted) return;
        setCatalogPhase(err instanceof ApiError && err.status === 401 ? "signed-out" : "error");
      }
    }
    void load();
    return () => controller.abort();
  }, [catalogAttempt, daily]);

  useEffect(() => {
    if (daily) return;
    const controller = new AbortController();
    async function load() {
      try {
        const list = parseGames(await api("/v1/games", controller.signal));
        if (controller.signal.aborted) return;
        setGames(list);
        setSelectedGame(previous => preferredGame(list, previous === DEFAULT_GAME ? "" : previous));
        setGamesPhase("ready");
      } catch (err) {
        if (controller.signal.aborted) return;
        setGamesPhase(err instanceof ApiError && err.status === 401 ? "signed-out" : "error");
      }
    }
    void load();
    return () => controller.abort();
  }, [daily, gamesAttempt]);

  const byomSelected = !daily && arenas.some(arena => arena.id === selectedId && arena.kind === "byom");
  useEffect(() => {
    if (!byomSelected) return;
    const controller = new AbortController();
    Promise.all([api("/v1/bilc/devices", controller.signal), api("/v1/endpoints", controller.signal)]).then(([deviceData, endpointData]) => {
      const list = parseBilcDevices(deviceData);
      const saved = parseEndpoints(endpointData);
      if (controller.signal.aborted) return;
      setDevices(list);
      setEndpoints(saved);
      setDevicesError(false);
      const ready = [...list.filter(device => device.status === "idle").flatMap(deviceSources), ...saved.map(endpoint => `endpoint:${endpoint.id}`)];
      setDeviceId(previous => ready.includes(previous) ? previous : ready[0] ?? "");
    }).catch(() => {
      if (!controller.signal.aborted) setDevicesError(true);
    });
    return () => controller.abort();
  }, [byomSelected, devicesAttempt]);

  // Opens the BILC app on this computer with a fresh pairing code for this account; the app only
  // fills it in, and connects when the player confirms there (PROTOCOL.md, "BILC app link").
  async function openApp() {
    if (appOpen === "opening") return;
    setAppOpen("opening");
    try {
      const { code } = parsePairingCode(await api("/v1/bilc/pairing-codes", undefined, "POST"));
      window.location.href = appLink(code, (devices ?? []).map(device => device.id));
      setAppOpen("sent");
      refreshDevices();
    } catch {
      setAppOpen("error");
    }
  }

  function refreshDevices() {
    setDevicesAttempt(value => value + 1);
  }

  function refreshArenas() {
    setCatalogPhase("loading");
    setCatalogAttempt(value => value + 1);
  }

  function refreshGames() {
    setGamesPhase("loading");
    setGamesAttempt(value => value + 1);
  }

  async function joinSelectedArena() {
    const arena = arenas.find(candidate => candidate.id === selectedId);
    if (!arena || (arena.kind === "byom" && !deviceReady)) return;
    const failure = await join(arena, daily, deviceId, daily ? DEFAULT_GAME : selectedGame);
    if (failure === "device") refreshDevices();
    if (failure === "arena") {
      setSelectedId("");
      refreshArenas();
    }
    if (failure === "challenge") onChallengeDone?.();
  }

  // The shared header takes over once a queue starts on the challenge page.
  if (daily && showQueueIndicator(queueState)) return null;
  if (phase === "finishing") return <div className="panel p-panel">
    <p className="text-base font-bold" role="status">Waiting for your previous debate to end…</p>
    <p className="mt-2 text-sm text-ink-muted">You can join a new queue once the debate ends.</p>
  </div>;

  const queued = phase === "queued";
  const deviceReady = (devices?.some(device => deviceSources(device).includes(deviceId) && device.status === "idle") ?? false)
    || (endpoints?.some(endpoint => `endpoint:${endpoint.id}` === deviceId) ?? false);
  const noSources = devices?.length === 0 && endpoints?.length === 0;
  const gameReady = daily || (gamesPhase === "ready" && games.some(game => game.id === selectedGame));
  const canJoin = catalogPhase === "ready" && gameReady && arenas.some(arena => arena.id === selectedId && (arena.kind === "provided" || (byomSelected && deviceReady)));
  // The daily challenge is played on the provided models only.
  const listed = daily ? arenas.filter(arena => arena.kind === "provided") : arenas;
  const selectionLocked = phase !== "idle" || catalogPhase !== "ready" || (!daily && gamesPhase !== "ready");
  const showQueue = queue !== null || phase === "matched";
  const signedOut = phase === "signed-out" || catalogPhase === "signed-out" || (!daily && gamesPhase === "signed-out");
  const waiting = queued || phase === "joining" || phase === "checking" || phase === "cancelling";
  const blockedByLobby = customLobby !== null && !showQueue && !signedOut;
  const buttonDisabled = !queued && (waiting || !canJoin || blockedByLobby);
  const activeGame = games.find(item => item.id === selectedGame);
  const title = {
    checking: "Checking queue…", idle: daily ? "Ready for today’s challenge?" : "Choose your arena", joining: "Joining queue…",
    cancelling: "Leaving queue…", queued: "Finding an opponent…", matched: "Opponent found!", error: "Queue status unavailable", "signed-out": "Join the match",
  }[phase];

  const smallLink = "font-semibold text-accent-ink underline underline-offset-2 focus-ring";
  const select = "h-12 w-full rounded-control border border-line-strong bg-inset px-3 text-sm text-ink transition-colors duration-(--duration-fast) hover:border-ink-faint disabled:text-ink-muted disabled:hover:border-line-strong focus-ring";
  return <div className={`min-w-0 rounded-panel border p-panel shadow-raised transition-[border-color,background-color] duration-(--duration-slow) ${queued ? "border-accent/40 bg-accent-wash" : "border-line bg-inset/60"}`}>
    <div className="mb-5 flex min-h-8 items-center gap-3">
      {waiting && <QueueSearchRing />}
      <h2 className={`text-base font-bold ${queued ? "text-accent-ink" : "text-ink"}`}>{title}</h2>
    </div>
    <span role="status" className="sr-only">{phase === "idle" ? "" : title}</span>
    {!daily && !showQueue && <div className="mb-4">
      <label htmlFor="queue-game" className="eyebrow mb-2 block">Game</label>
      <select id="queue-game" autoComplete="off" value={selectedGame} onChange={event => { setSelectedGame(event.target.value); saveSelectedGame(event.target.value); }} disabled={selectionLocked} className={select}>
        {gamesPhase !== "ready" && <option value={DEFAULT_GAME}>{signedOut ? "Sign in to choose a game" : gamesPhase === "loading" ? "Loading games…" : "Games unavailable"}</option>}
        {games.map(game => <option key={game.id} value={game.id}>{game.name}</option>)}
      </select>
      <div aria-live="polite" className="mt-1.5 text-xs text-ink-muted">
        {gamesPhase === "error" ? <p className="text-danger">Couldn’t load games. <button type="button" onClick={refreshGames} className={smallLink}>Retry games</button></p>
          : activeGame?.description ? <p>{activeGame.description}</p>
          : null}
      </div>
    </div>}
    {!daily && !showQueue && <div role="group" aria-label="Model source" className="mb-5 flex flex-wrap gap-2">
      <Button size="sm" variant={!byomSelected ? "secondary" : "ghost"} aria-pressed={!byomSelected} aria-disabled={selectionLocked} onClick={() => { if (!selectionLocked && byomSelected) { const id = arenas.find(arena => arena.kind === "provided")?.id ?? ""; setSelectedId(id); saveSelectedArena(id); } }}>Provided models</Button>
      <Button size="sm" variant={byomSelected ? "secondary" : "ghost"} aria-pressed={byomSelected} aria-disabled={selectionLocked || !arenas.some(arena => arena.kind === "byom")} onClick={() => { if (!selectionLocked) { const id = arenas.find(arena => arena.kind === "byom")?.id; if (id) { setSelectedId(id); saveSelectedArena(id); } } }}>Bring your own model</Button>
    </div>}
    {byomSelected && !showQueue ? <p className="mb-3 text-sm text-ink-muted">Play with your own model: one on your computer through BILC, or any API with your own key.</p> : <ModelPicker
      arenas={listed.filter(arena => arena.kind === "provided")}
      value={selectedId} locked={selectionLocked}
      queueLabel={queue ? queueName(queue) : undefined}
      placeholder={signedOut ? "Sign in to choose an arena" : catalogPhase === "loading" ? "Loading arenas…" : "Choose an arena"}
      onChange={id => { setSelectedId(id); saveSelectedArena(id); }}
    />}
    <div aria-live="polite" className="mt-2 text-xs text-ink-muted">
      {catalogPhase === "loading" && <p>Loading arenas…</p>}
      {catalogPhase === "error" && <p className="text-danger">Couldn’t load arenas. <button type="button" onClick={refreshArenas} className={smallLink}>Retry arenas</button></p>}
      {catalogPhase === "ready" && !arenas.some(arena => arena.kind === "provided") && <p>No arenas available yet. <button type="button" onClick={refreshArenas} className={smallLink}>Refresh arenas</button></p>}
      {signedOut && <p>Sign in to choose an arena.</p>}
      {queue?.mode === null && <p>Your queue’s model will be shown when the match starts.</p>}
    </div>
    {byomSelected && !showQueue && <>
      <DropdownSelect label="Your model" className="mt-3" value={deviceId} onChange={setDeviceId}
        groups={ownModelGroups(devices ?? [], endpoints ?? [])} disabled={selectionLocked || devices === null || endpoints === null}
        placeholder={devicesError ? "Couldn’t load your models" : devices === null || endpoints === null ? "Loading your models…"
          : noSources ? "No devices or endpoints yet" : "Nothing ready to play"} />
      <div aria-live="polite" className="mt-2 text-xs text-ink-muted">
        {devicesError ? <p className="text-danger">Couldn’t load your models. <button type="button" onClick={refreshDevices} className={smallLink}>Retry</button></p>
          : noSources ? <p><Link href="/endpoints" className={smallLink}>Add an API endpoint</Link> or pair a computer running your model: <Link href="/bilc" className={smallLink}>Connect a device</Link>. <AppDownloadLink className={smallLink} suffix=" to do it with a few clicks." /></p>
          : devices && endpoints && !deviceReady ? <p>None of your devices is online. Press Start in the BILC app (or run <span className="font-mono">bilc run</span>) on one, then <button type="button" onClick={refreshDevices} className={smallLink}>refresh</button>, or <Link href="/endpoints" className={smallLink}>add an API endpoint</Link>.</p>
          : deviceId.startsWith("endpoint:") ? <p>Check your model on <Link href="/endpoints" className={smallLink}>API endpoints</Link>. If only your model fails a turn, you lose the match and your Elo stays the same.</p>
          : null}
      </div>
    </>}
    <div className="flex min-h-12 items-center justify-between gap-2 text-xs text-ink-faint">
      <span>{queue ? "Time in queue" : showQueue ? "Your arena will be confirmed when the match starts." : byomSelected ? "Paired with models of a similar size" : selectedId === "quick" ? "Quick Queue picks an available provided model for you." : "Your opponent may pick a different model."}</span>
      {queue && phase !== "matched" && <QueueElapsed since={queue.elapsedSince} className="stat text-2xl text-accent-ink" />}
    </div>
    {asyncOffer && <div className="mb-3 rounded-control border border-accent/35 bg-accent-wash px-3 py-3 sm:px-4">
      <p className="text-sm font-semibold">No opponent yet?</p>
      <p id="async-offer" className="mt-1 text-sm leading-relaxed text-ink-muted">Post a challenge: choose your side and write your prompt now. The debate plays when another player answers it, and the result arrives in your notifications. Unanswered challenges expire after 12 hours.</p>
      <Button size="md" className="mt-3" aria-describedby="async-offer" aria-disabled={posting} onClick={() => { if (!posting) postChallenge(); }}>{posting ? "Posting…" : "Post a challenge"}</Button>
    </div>}
    <div role="status" id={lobbyNoticeId}>
      {blockedByLobby && <p className="mb-3 rounded-control border border-line bg-surface px-3 py-2 text-sm text-ink">
        Leave your <Link href="/lobby" className={smallLink}>custom lobby</Link> before joining a queue.
      </p>}
    </div>
    {phase === "matched" ? <p role="status" className="py-3 text-sm font-semibold text-accent-ink">Opponent found. Entering the arena…</p>
      : signedOut && !queue ? <Link href="/login" className={buttonClass("primary", "lg", "w-full")}>Sign in to queue</Link>
      : phase === "error" ? <div className="flex flex-wrap gap-2"><Button variant="primary" size="lg" className="flex-1" onClick={retry}>Retry queue status</Button>{queue && <Button size="lg" onClick={cancel}>Cancel queue</Button>}</div>
      // Firefox restores native disabled state on reload, which can break hydration.
      : <div className="flex flex-wrap gap-2">
        <Button variant={queued ? "secondary" : "primary"} size="lg" className="min-w-40 flex-1" aria-disabled={buttonDisabled} aria-describedby={blockedByLobby ? lobbyNoticeId : undefined} onClick={() => { if (!buttonDisabled) { if (queued) cancel(); else void joinSelectedArena(); } }}>{queued ? "Cancel queue" : phase === "cancelling" ? "Cancelling…" : phase === "checking" ? "Checking…" : phase === "joining" ? "Joining…" : "Find match"}</Button>
        {byomSelected && !showQueue && <Button size="lg" aria-disabled={appOpen === "opening"} onClick={() => void openApp()}>{appOpen === "opening" ? "Opening…" : "Open BILC app"}</Button>}
      </div>}
    {byomSelected && !showQueue && appOpen !== "idle" && appOpen !== "opening" && <p role="status" className="mt-2 text-xs leading-relaxed text-ink-muted">
      {appOpen === "error" ? <span className="text-danger">Couldn’t get a pairing code. Try again in a minute.</span>
        : <>The BILC app should open and offer to connect to this account. Nothing happened? <AppDownloadLink className={smallLink} suffix=", then press Open BILC app again." /></>}
    </p>}
    {error && <p role="alert" className="mt-3 text-xs leading-relaxed text-danger">{error}</p>}
    <p className="mt-3 text-center text-xs leading-relaxed text-ink-faint">{phase === "matched" ? "Your match is ready." : queued ? "You can leave the queue anytime before an opponent is found." : byomSelected ? deviceReady ? (deviceId.startsWith("endpoint:") ? "Your endpoint is selected." : "Your device is ready.") : "Choose a device or endpoint to find a match." : "You write one prompt, your model competes, and an AI judge picks the winner."}</p>
  </div>;
}
