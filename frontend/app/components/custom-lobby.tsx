"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import {
  DEFAULT_GAME_OPTIONS, displayName, getGameMeta, parseArenas, parseBilcDevices, parseEndpoints, parseFriendPage, parseGames, parseLobby, parseTopicPage,
  type Arena, type BilcDevice, type Friend, type GameOption, type ListedTopic, type Lobby, type LobbyModel, type ModelEndpoint, type UserPublic,
} from "../lib/protocol";
import Avatar from "./avatar";
import Button, { buttonClass, linkClass } from "./button";
import ChickenArt from "./chicken";
import DropdownSelect, { type DropdownOption } from "./dropdown-select";
import EmptyState from "./empty-state";
import ErrorState from "./error-state";
import LobbyChat from "./lobby-chat";
import Modal from "./modal";
import { providedModelOption } from "./model-picker";
import PageHeader from "./page-header";
import { useSession } from "./providers/session-provider";
import { useSocial } from "./providers/social-provider";
import Skeleton from "./skeleton";

const MAX_MEMBERS = 8;

function problem(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError && caught.code === "RATE_LIMITED") return "Too many changes at once. Wait a few seconds.";
  return caught instanceof ApiError && caught.detail ? caught.detail : fallback;
}

// Custom lobbies (PROTOCOL.md, "Custom lobbies"): the caller's lobby, live from the social socket.
export default function CustomLobby() {
  const { lobby, connected, notice, clearNotice, setLobby } = useSocial();
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);

  // The socket sends the lobby too; this covers a slow or failed socket.
  useEffect(() => {
    const controller = new AbortController();
    api("/v1/lobbies/current", controller.signal).then(data => {
      const current = (data as { lobby: unknown }).lobby;
      setLobby(current ? parseLobby(current) : null);
      setPhase("ready");
    }).catch(() => { if (!controller.signal.aborted) setPhase(connected ? "ready" : "error"); });
    return () => controller.abort();
  }, [attempt, setLobby, connected]);

  return <main aria-labelledby="custom-lobby-title" className="mx-auto w-full max-w-[1240px] px-gutter py-8">
    {lobby ? <LobbyRoom lobby={lobby} /> : <>
      <PageHeader id="custom-lobby-title" title="Custom lobby"
        description="Play unranked debates with up to seven friends. The host picks the topic and who debates; each player picks their own model." />
      {notice && <p role="alert" className="mb-stack rounded-control border border-line bg-surface px-4 py-3 text-sm">
        {notice === "kicked" ? "The host removed you from the lobby. You can join again if they invite you." : "You left the lobby because you went offline."}
        <button type="button" onClick={clearNotice} className={`${linkClass} ml-3`}>Dismiss</button>
      </p>}
      {phase === "loading" && !connected ? <Skeleton label="Loading your lobby…" variant="block" height="h-40" />
        : phase === "error" ? <ErrorState message="Couldn’t load your lobby." onRetry={() => setAttempt(value => value + 1)} />
        : <NoLobby />}
    </>}
  </main>;
}

function NoLobby() {
  const { setLobby } = useSocial();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function create() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      setLobby(parseLobby(await api("/v1/lobbies", undefined, "POST")));
    } catch (caught) {
      setError(problem(caught, "Couldn’t create a lobby. Try again."));
    } finally {
      setBusy(false);
    }
  }

  return <EmptyState title="You’re not in a lobby"
    action={<div className="flex flex-col items-center gap-2">
      <Button variant="primary" size="lg" aria-disabled={busy} onClick={() => void create()}>{busy ? "Creating…" : "Create a lobby"}</Button>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>}>
    Create one and invite friends who are online, or accept an invite when one arrives.
  </EmptyState>;
}

function LobbyRoom({ lobby }: { lobby: Lobby }) {
  const { user } = useSession();
  const { setLobby } = useSocial();
  const [error, setError] = useState("");
  const [leaving, setLeaving] = useState(false);
  const [kicking, setKicking] = useState<UserPublic | null>(null);
  const isHost = lobby.host_id === user?.id;
  const playing = lobby.match_id !== null;
  const base = `/v1/lobbies/${encodeURIComponent(lobby.id)}`;
  const seated = lobby.seats.some(seat => seat.user_id === user?.id);

  async function act(path: string, method: string, body?: unknown, fallback = "That didn’t work. Try again.") {
    setError("");
    try {
      const data = await api(`${base}${path}`, undefined, method, body);
      if (data && typeof data === "object" && "members" in data) setLobby(parseLobby(data));
      return true;
    } catch (caught) {
      setError(problem(caught, fallback));
      return false;
    }
  }

  async function leave() {
    if (leaving || !user) return;
    setLeaving(true);
    if (await act(`/members/${encodeURIComponent(user.id)}`, "DELETE")) setLobby(null);
    setLeaving(false);
  }

  const ready = lobby.seats.every(seat => seat.user_id && seat.model);
  const gameMeta = getGameMeta(lobby.game);
  const isDebate = gameMeta.name === "Debate";
  return <>
    <PageHeader id="custom-lobby-title" title="Custom lobby"
      description={isHost ? "You’re the host: pick the game and topic, seat two players, and start when both have a model." : "The host picks the game, topic, and who plays. If you’re seated, pick your model."}
      actions={<Button aria-disabled={leaving} onClick={() => void leave()}>{leaving ? "Leaving…" : "Leave lobby"}</Button>} />
    {error && <p role="alert" className="mb-stack text-sm text-danger">{error}</p>}
    {playing && <div className="panel mb-stack flex flex-wrap items-center justify-between gap-3 p-panel">
      <p className="text-sm"><span className="font-semibold">A {isDebate ? "debate" : "match"} is running.</span> <span className="text-ink-muted">Settings unlock when it ends.</span></p>
      <Link href={`/match/${encodeURIComponent(lobby.match_id!)}`} className={buttonClass("primary", "md")}>{seated ? `Go to your ${isDebate ? "debate" : "match"}` : `Watch the ${isDebate ? "debate" : "match"}`}</Link>
    </div>}
    <div className="grid items-start gap-stack lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      <div className="grid min-w-0 gap-stack">
        <TopicPanel lobby={lobby} isHost={isHost && !playing} act={act} />
        <section aria-labelledby="seats-title" className="panel min-w-0 p-panel">
          <h2 id="seats-title" className="text-base font-bold">Players</h2>
          <p className="mt-1 text-sm text-ink-muted">{gameMeta.has_positions ? "Sides are picked at the start of the debate, first come first served. Custom debates don’t change Elo." : "Custom matches don’t change Elo."}</p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {lobby.seats.map((seat, index) => <Seat key={index} lobby={lobby} index={index} isHost={isHost && !playing} locked={playing} act={act} />)}
          </div>
          {isHost && <div className="mt-5 flex flex-wrap items-center justify-end gap-3">
            {!ready && !playing && <p className="text-sm text-ink-muted">Seat two players and wait for both to pick a model.</p>}
            <Button variant="primary" size="lg" aria-disabled={!ready || playing} onClick={() => { if (ready && !playing) void act("/start", "POST", undefined, `Couldn’t start the ${isDebate ? "debate" : "match"}.`); }}>{isDebate ? "Start debate" : "Start match"}</Button>
          </div>}
        </section>
        <JudgePanel lobby={lobby} isHost={isHost && !playing} act={act} />
      </div>
      <div className="grid min-w-0 gap-stack">
        <Members lobby={lobby} isHost={isHost} onKick={setKicking} />
        {isHost && <InviteFriends lobby={lobby} act={act} />}
        <LobbyChat lobby={lobby} className="max-h-[32rem]" />
      </div>
    </div>
    <KickDialog target={kicking} onClose={() => setKicking(null)}
      onConfirm={async target => { if (await act(`/members/${encodeURIComponent(target.id)}`, "DELETE")) setKicking(null); }} />
  </>;
}

type Act = (path: string, method: string, body?: unknown, fallback?: string) => Promise<boolean>;

function TopicPanel({ lobby, isHost, act }: { lobby: Lobby; isHost: boolean; act: Act }) {
  const [mode, setMode] = useState<"random" | "listed" | "custom">(lobby.topic.kind);
  const [query, setQuery] = useState("");
  const [topics, setTopics] = useState<ListedTopic[] | null>(null);
  const [games, setGames] = useState<GameOption[]>(DEFAULT_GAME_OPTIONS);
  // Each Shuffle press asks the server for a new random handful.
  const [shuffles, setShuffles] = useState(0);
  const browsing = !query.trim();
  const [custom, setCustom] = useState({ topic: "", pro: "", con: "" });
  const current = lobby.topic.topic;
  const gameMeta = getGameMeta(lobby.game);

  useEffect(() => {
    const controller = new AbortController();
    api("/v1/games", controller.signal)
      .then(data => { const loaded = parseGames(data); if (loaded.length) setGames(loaded); })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!isHost || mode !== "listed") return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      // With nothing typed, a fresh random mix each time; a search lists its matches in order.
      const params = query.trim() ? `q=${encodeURIComponent(query.trim())}` : "shuffle=true";
      api(`/v1/topics?limit=20&game=${encodeURIComponent(lobby.game)}&${params}`, controller.signal)
        .then(data => setTopics(parseTopicPage(data).items)).catch(() => { if (!controller.signal.aborted) setTopics([]); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [isHost, mode, query, shuffles, lobby.game]);

  async function saveCustom(event: FormEvent) {
    event.preventDefault();
    const payload = gameMeta.has_positions
      ? { kind: "custom", topic: custom.topic, pro_position: custom.pro || null, con_position: custom.con || null }
      : { kind: "custom", topic: custom.topic };
    await act("", "PATCH", { topic: payload }, "Couldn’t save that topic.");
  }

  return <section aria-labelledby="topic-title" className="panel min-w-0 p-panel">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id="topic-title" className="text-base font-bold">{gameMeta.topic_label}</h2>
      {isHost ? <label className="flex items-center gap-2 text-xs font-semibold text-ink-muted">Game
        <select aria-label="Game" value={lobby.game} autoComplete="off"
          onChange={event => { setMode("random"); setTopics(null); void act("", "PATCH", { game: event.target.value }, "Couldn’t change the game."); }}
          className="h-9 rounded-control border border-line-strong bg-inset px-2.5 text-sm font-normal text-ink focus-ring">
          {games.map(option => <option key={option.id} value={option.name}>{option.name}</option>)}
        </select>
      </label> : <span className="rounded-control border border-line px-2.5 py-0.5 text-xs font-semibold text-ink-muted">{lobby.game}</span>}
    </div>
    {current ? <div className="mt-2">
      <p className="text-lg font-semibold wrap-anywhere">{current.topic}</p>
      {gameMeta.has_positions && <p className="mt-1 text-sm text-ink-muted wrap-anywhere"><span className="text-side-pro">Pro</span> · {current.pro_position} <span className="mx-1">/</span> <span className="text-side-con">Con</span> · {current.con_position}</p>}
    </div> : <p className="mt-2 text-sm text-ink-muted">A random {gameMeta.topic_label.toLowerCase()} for {lobby.game}, picked when the {gameMeta.name === "Debate" ? "debate" : "match"} starts.</p>}
    {isHost && <>
      <div role="radiogroup" aria-label="Topic source" className="mt-4 flex flex-wrap gap-2">
        {([["random", "Random"], ["listed", "From the list"], ["custom", "Write your own"]] as const).map(([value, label]) =>
          <Button key={value} size="sm" role="radio" aria-checked={mode === value} variant={mode === value ? "secondary" : "ghost"}
            onClick={() => { setMode(value); if (value === "random" && lobby.topic.kind !== "random") void act("", "PATCH", { topic: { kind: "random" } }); }}>{label}</Button>)}
      </div>
      {mode === "listed" && <div className="mt-3">
        <label htmlFor="topic-search" className="sr-only">Search topics</label>
        <div className="flex gap-2">
          <input id="topic-search" value={query} onChange={event => setQuery(event.target.value)} maxLength={100} autoComplete="off" placeholder={`Search ${lobby.game.toLowerCase()} topics`}
            className="h-11 min-w-0 flex-1 rounded-control border border-line-strong bg-inset px-3.5 text-sm text-ink placeholder:text-ink-faint focus-ring" />
          {browsing && <Button className="h-11" onClick={() => setShuffles(count => count + 1)}>Shuffle</Button>}
        </div>
        <ul className="well mt-2 max-h-56 overflow-y-auto p-1.5">
          {topics === null ? <li className="px-2 py-2 text-sm text-ink-faint">Loading…</li>
            : topics.length === 0 ? <li className="px-2 py-2 text-sm text-ink-faint">No topics match.</li>
            : topics.map(topic => <li key={topic.id}>
              <button type="button" onClick={() => void act("", "PATCH", { topic: { kind: "listed", topic_id: topic.id } })}
                aria-current={lobby.topic.topic_id === topic.id ? "true" : undefined}
                className={`w-full rounded-control px-2.5 py-2 text-left text-sm focus-ring hover:bg-white/[0.05] ${lobby.topic.topic_id === topic.id ? "bg-accent-wash text-accent-ink" : ""}`}>
                <span className="text-ink-faint">{topic.category} · </span>{topic.topic}
              </button>
            </li>)}
        </ul>
      </div>}
      {mode === "custom" && <form method="post" onSubmit={saveCustom} className="mt-3 grid gap-2">
        <label className="grid gap-1 text-sm font-semibold">{gameMeta.topic_label}
          <input value={custom.topic} onChange={event => setCustom({ ...custom, topic: event.target.value })} maxLength={200} required autoComplete="off"
            className="h-11 rounded-control border border-line-strong bg-inset px-3.5 font-normal text-ink focus-ring" />
        </label>
        {gameMeta.has_positions && <div className="grid gap-2 sm:grid-cols-2">
          <label className="grid gap-1 text-sm font-semibold">Pro position <span className="font-normal text-ink-faint">Optional, “For” if blank</span>
            <input value={custom.pro} onChange={event => setCustom({ ...custom, pro: event.target.value })} maxLength={255} autoComplete="off"
              className="h-11 rounded-control border border-line-strong bg-inset px-3.5 font-normal text-ink focus-ring" />
          </label>
          <label className="grid gap-1 text-sm font-semibold">Con position <span className="font-normal text-ink-faint">Optional, “Against” if blank</span>
            <input value={custom.con} onChange={event => setCustom({ ...custom, con: event.target.value })} maxLength={255} autoComplete="off"
              className="h-11 rounded-control border border-line-strong bg-inset px-3.5 font-normal text-ink focus-ring" />
          </label>
        </div>}
        <div className="flex justify-end"><Button type="submit" aria-disabled={!custom.topic.trim()}>Use this topic</Button></div>
      </form>}
    </>}
  </section>;
}

function Seat({ lobby, index, isHost, locked, act }: { lobby: Lobby; index: number; isHost: boolean; locked: boolean; act: Act }) {
  const { user } = useSession();
  const seat = lobby.seats[index];
  const occupant = lobby.members.find(member => member.user.id === seat.user_id)?.user ?? null;
  const mine = seat.user_id !== null && seat.user_id === user?.id;

  return <div className="well min-w-0 p-4">
    <p className="eyebrow text-ink-muted">Player {index + 1}</p>
    {occupant ? <div className="mt-2 flex items-center gap-2.5">
      <Avatar name={displayName(occupant)} url={occupant.avatar_url} size={32} />
      <p className="min-w-0 truncate font-semibold">{displayName(occupant)}{mine && <span className="font-normal text-ink-muted"> (you)</span>}</p>
    </div> : <p className="mt-2 text-sm text-ink-faint">Empty seat</p>}
    {isHost && <DropdownSelect label="Seat" labelClassName="mb-1 block text-xs font-semibold text-ink-muted" compact className="mt-3"
      value={seat.user_id ?? ""} placeholder="Nobody"
      groups={[{ options: [
        { value: "", label: "Nobody" },
        ...lobby.members.map(({ user }) => ({ value: user.id, label: displayName(user), icon: <Avatar name={displayName(user)} url={user.avatar_url} size={24} /> })),
      ] }]}
      onChange={value => void act(`/seats/${index}`, "PUT", { user_id: value || null })} />}
    <div className="mt-3 border-t border-line pt-3">
      <p className="text-xs font-semibold text-ink-muted">Model</p>
      {mine && !locked ? <ModelChoice lobby={lobby} current={seat.model} act={act} />
        : seat.model ? <ModelName model={seat.model} mine={mine} /> : <p className="mt-1 text-sm text-ink-faint">{occupant ? "Not picked yet" : "—"}</p>}
    </div>
  </div>;
}

function ModelName({ model, mine }: { model: LobbyModel; mine: boolean }) {
  // A device or endpoint belongs to the seated player, who may be someone else.
  const owner = mine ? "Your" : "Their";
  return <p className="mt-1 flex items-center gap-2 text-sm font-semibold">
    {model.chicken && <ChickenArt chicken={model.chicken} size={24} still />}
    <span className="min-w-0 truncate">{model.name}</span>
    <span className="font-normal text-ink-faint">{model.kind === "cloud" ? "Provided model" : model.kind === "device" ? `${owner} device` : `${owner} endpoint`}</span>
  </p>;
}

// The host may let one of their saved endpoints judge instead of the site's judge (PROTOCOL.md, "Lobbies").
function JudgePanel({ lobby, isHost, act }: { lobby: Lobby; isHost: boolean; act: Act }) {
  const [endpoints, setEndpoints] = useState<ModelEndpoint[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!isHost) return;
    const controller = new AbortController();
    api("/v1/endpoints", controller.signal).then(data => setEndpoints(parseEndpoints(data)))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [isHost]);

  const judge = lobby.judge;
  return <section aria-labelledby="judge-title" className="panel min-w-0 p-panel">
    <h2 id="judge-title" className="text-base font-bold">Judge</h2>
    <p className="mt-1 text-sm text-ink-muted">{isHost
      ? "The site’s judge decides by default. You can pick one of your saved endpoints instead. If it doesn’t return a verdict, the debate doesn’t count."
      : "The host picks who judges the debate."}</p>
    {!isHost ? <div className="mt-3">{judge ? <ModelName model={judge} mine={false} /> : <p className="text-sm font-semibold">Site judge</p>}</div>
      : failed ? <p className="mt-3 text-sm text-danger">Couldn’t load your endpoints.</p>
      : !endpoints ? <p className="mt-3 text-sm text-ink-faint">Loading your endpoints…</p>
      : <>
        <label htmlFor="lobby-judge" className="sr-only">Judge</label>
        <select id="lobby-judge" value={judge?.id ?? ""} autoComplete="off"
          onChange={event => void act("/judge", "PUT", { endpoint_id: event.target.value || null }, "Couldn’t change the judge.")}
          className="mt-3 h-10 w-full rounded-control border border-line-strong bg-inset px-2.5 text-sm text-ink focus-ring">
          <option value="">Site judge</option>
          {endpoints.length > 0 && <optgroup label="Your endpoints">
            {endpoints.map(endpoint => <option key={endpoint.id} value={endpoint.id}>{endpoint.name} ({endpoint.model})</option>)}
          </optgroup>}
        </select>
        {endpoints.length === 0 && <p className="mt-2 text-sm text-ink-muted">Save an endpoint on the <Link href="/endpoints" className={linkClass}>Endpoints</Link> page to use it as a judge.</p>}
      </>}
  </section>;
}

type Option = DropdownOption & { group: "Provided models" | "Your devices" | "Your endpoints"; body: Record<string, string> };

function ModelChoice({ lobby, current, act }: { lobby: Lobby; current: LobbyModel | null; act: Act }) {
  const [options, setOptions] = useState<Option[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([api("/v1/arenas", controller.signal), api("/v1/bilc/devices", controller.signal), api("/v1/endpoints", controller.signal)])
      .then(([arenaData, deviceData, endpointData]) => {
        const arenas: Arena[] = parseArenas(arenaData).filter(arena => arena.kind === "provided");
        const devices: BilcDevice[] = parseBilcDevices(deviceData);
        const endpoints: ModelEndpoint[] = parseEndpoints(endpointData);
        setOptions([
          ...arenas.map(arena => ({ ...providedModelOption(arena, `cloud:${arena.id}`), group: "Provided models" as const, body: { model_id: arena.id } })),
          ...devices.flatMap(device => device.models.map(model => ({ value: `device:${model.id}`, label: model.name, detail: `${device.name}${device.status === "idle" ? "" : device.status === "busy" ? " (in a debate)" : " (offline)"}`,
            group: "Your devices" as const, body: { bilc_model_id: model.id } }))),
          ...endpoints.map(endpoint => ({ value: `endpoint:${endpoint.id}`, label: endpoint.name, detail: endpoint.model, group: "Your endpoints" as const, body: { endpoint_id: endpoint.id } })),
        ]);
      }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [lobby.id]);

  if (failed) return <p className="mt-1 text-sm text-danger">Couldn’t load your models.</p>;
  if (!options) return <p className="mt-1 text-sm text-ink-faint">Loading your models…</p>;
  const groups = (["Provided models", "Your devices", "Your endpoints"] as const)
    .map(label => ({ label, options: options.filter(option => option.group === label) }))
    .filter(group => group.options.length);
  const value = current ? `${current.kind}:${current.id}` : "";
  return <DropdownSelect label="Your model" labelClassName="sr-only" compact className="mt-1"
    groups={groups} value={value} placeholder={current?.name ?? (options.length ? "Pick a model" : "No models available")}
    onChange={value => {
      const option = options.find(item => item.value === value);
      if (option) void act("/model", "PUT", option.body, "Couldn’t pick that model.");
    }} />;
}

function Members({ lobby, isHost, onKick }: { lobby: Lobby; isHost: boolean; onKick: (user: UserPublic) => void }) {
  const { user } = useSession();
  const playing = new Set(lobby.match_id ? lobby.seats.map(seat => seat.user_id) : []);
  return <section aria-labelledby="members-title" className="panel min-w-0 p-panel">
    <h2 id="members-title" className="text-base font-bold">In the lobby <span className="font-normal text-ink-muted">{lobby.members.length} of {MAX_MEMBERS}</span></h2>
    <ul className="mt-3 grid gap-1.5">
      {lobby.members.map(({ user: member }) => <li key={member.id} className="flex min-h-11 items-center gap-2.5">
        <Avatar name={displayName(member)} url={member.avatar_url} size={28} />
        <span className="min-w-0 flex-1 truncate text-sm font-semibold">{displayName(member)}
          {member.id === user?.id && <span className="font-normal text-ink-muted"> (you)</span>}
          {member.id === lobby.host_id && <span className="font-normal text-ink-muted"> · Host</span>}
        </span>
        {isHost && member.id !== user?.id && !playing.has(member.id) &&
          <Button variant="ghost" size="sm" onClick={() => onKick(member)} aria-label={`Remove ${displayName(member)} from the lobby`}>Remove</Button>}
      </li>)}
    </ul>
  </section>;
}

function InviteFriends({ lobby, act }: { lobby: Lobby; act: Act }) {
  const { isOnline } = useSocial();
  const [friends, setFriends] = useState<Friend[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api("/v1/friends?limit=100", controller.signal).then(data => setFriends(parseFriendPage(data).items))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, []);

  const members = new Set(lobby.members.map(member => member.user.id));
  const invited = new Set(lobby.invited.map(invitee => invitee.id));
  const candidates = (friends ?? []).filter(friend => !members.has(friend.id));
  const online = candidates.filter(friend => isOnline(friend.id) || friend.online);
  const full = lobby.members.length >= MAX_MEMBERS;

  return <section aria-labelledby="invite-title" className="panel min-w-0 p-panel">
    <h2 id="invite-title" className="text-base font-bold">Invite friends</h2>
    {failed ? <p className="mt-2 text-sm text-danger">Couldn’t load your friends.</p>
      : friends === null ? <p className="mt-2 text-sm text-ink-faint">Loading…</p>
      : online.length === 0 ? <p className="mt-2 text-sm text-ink-muted">{candidates.length ? "None of your friends are online right now." : "Add friends from their profiles to invite them."}</p>
      : <ul className="mt-3 grid gap-1.5">
        {online.map(friend => <li key={friend.id} className="flex min-h-11 items-center gap-2.5">
          <Avatar name={displayName(friend)} url={friend.avatar_url} size={28} />
          <span className="min-w-0 flex-1 truncate text-sm font-semibold">{displayName(friend)} <span className="font-normal text-win">Online</span></span>
          {invited.has(friend.id) ? <span className="text-sm text-ink-muted">Invited</span>
            : <Button size="sm" aria-disabled={full} onClick={() => { if (!full) void act("/invites", "POST", { user_id: friend.id }, "Couldn’t send the invite."); }}>Invite</Button>}
        </li>)}
      </ul>}
    {full && <p className="mt-2 text-sm text-ink-muted">The lobby is full.</p>}
  </section>;
}

function KickDialog({ target, onClose, onConfirm }: { target: UserPublic | null; onClose: () => void; onConfirm: (user: UserPublic) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const name = target ? displayName(target) : "";
  return <Modal open={target !== null} busy={busy} onClose={onClose} title={`Remove ${name}?`} width="sm"
    description="They’ll leave the lobby and need a new invite to come back.">
    <form method="dialog" className="mt-6 flex justify-end gap-2">
      <Button type="submit" autoFocus aria-disabled={busy}>Cancel</Button>
      <Button variant="danger" aria-disabled={busy} onClick={async () => {
        if (busy || !target) return;
        setBusy(true);
        await onConfirm(target);
        setBusy(false);
      }}>{busy ? "Removing…" : "Remove"}</Button>
    </form>
  </Modal>;
}
