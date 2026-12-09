"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, type ReactNode } from "react";
import { backendUrl } from "../../lib/auth";
import { parseSocialMessage, type Lobby, type LobbyInvite, type SocialMessage } from "../../lib/protocol";
import { useSession } from "./session-provider";

// The social socket (PROTOCOL.md, "WebSocket — social"): friends' presence, lobby invites, the
// caller's custom lobby, and its chat. One per tab while signed in; it reconnects with backoff.
type Notice = "kicked" | "offline" | null;
type State = { connected: boolean; online: Set<string>; lobby: Lobby | null; invites: LobbyInvite[]; notice: Notice };
type Action = SocialMessage | { type: "CONNECTED" | "DISCONNECTED" | "CLEAR_NOTICE" | "SIGNED_OUT" } | { type: "SET_LOBBY"; lobby: Lobby | null }
  | { type: "DROP_INVITE"; lobby_id: string };

const MAX_MESSAGES = 100;
const initialState: State = { connected: false, online: new Set(), lobby: null, invites: [], notice: null };

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "CONNECTED": return { ...state, connected: true };
    case "DISCONNECTED": return { ...state, connected: false };
    case "SIGNED_OUT": return initialState;
    case "CLEAR_NOTICE": return { ...state, notice: null };
    case "SET_LOBBY": return { ...state, lobby: action.lobby };
    case "DROP_INVITE": return { ...state, invites: state.invites.filter(invite => invite.lobby_id !== action.lobby_id) };
    case "SOCIAL_READY": return { ...state, online: new Set(action.payload.online_friends), lobby: action.payload.lobby, invites: action.payload.invites };
    case "FRIEND_PRESENCE": {
      const online = new Set(state.online);
      if (action.payload.online) online.add(action.payload.user_id); else online.delete(action.payload.user_id);
      return { ...state, online };
    }
    case "LOBBY_INVITE": return { ...state, invites: [action.payload, ...state.invites.filter(invite => invite.lobby_id !== action.payload.lobby_id)] };
    case "LOBBY_INVITE_CLOSED": return { ...state, invites: state.invites.filter(invite => invite.lobby_id !== action.payload.lobby_id) };
    case "LOBBY_UPDATE": return { ...state, lobby: action.payload, notice: null };
    case "LOBBY_CHAT": {
      const { lobby } = state;
      if (!lobby || lobby.id !== action.payload.lobby_id || lobby.messages.some(message => message.id === action.payload.message.id)) return state;
      return { ...state, lobby: { ...lobby, messages: [...lobby.messages, action.payload.message].slice(-MAX_MESSAGES) } };
    }
    case "LOBBY_REMOVED":
      if (state.lobby?.id !== action.payload.lobby_id) return state;
      return { ...state, lobby: null, notice: action.payload.reason === "left" ? null : action.payload.reason };
    default: return state;
  }
}

type SocialValue = State & {
  isOnline: (userId: string) => boolean;
  setLobby: (lobby: Lobby | null) => void; // apply a REST answer at once; the socket confirms it
  dropInvite: (lobbyId: string) => void;
  clearNotice: () => void;
};
const SocialContext = createContext<SocialValue | null>(null);

const RETRY_MS = [1000, 2000, 5000, 10000, 15000];

export default function SocialProvider({ children }: { children: ReactNode }) {
  const { status, user } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const [state, dispatch] = useReducer(reducer, initialState);
  const userId = status === "in" ? user?.id ?? null : null;
  // Read by the socket's handler, which outlives renders.
  const place = useRef({ pathname, router });
  useEffect(() => { place.current = { pathname, router }; }, [pathname, router]);

  useEffect(() => {
    if (!userId) {
      dispatch({ type: "SIGNED_OUT" });
      return;
    }
    let disposed = false;
    let socket: WebSocket | null = null;
    let attempt = 0;
    let retry: ReturnType<typeof setTimeout>;
    let silence: ReturnType<typeof setTimeout>;

    function connect() {
      const url = new URL(`${backendUrl}/v1/social/ws`);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(url);
      socket = ws;
      const watch = () => { clearTimeout(silence); silence = setTimeout(() => ws.close(), 45000); };
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "HELLO", payload: { protocol_version: 1 } }));
        watch();
      };
      ws.onmessage = event => {
        if (disposed) return;
        watch();
        let message: SocialMessage;
        try {
          message = parseSocialMessage(event.data);
        } catch {
          return; // ignore what we can't read; the next update replaces it
        }
        if (message.type === "HEARTBEAT") { ws.send(JSON.stringify(message)); return; }
        if (message.type === "SOCIAL_READY") { attempt = 0; dispatch({ type: "CONNECTED" }); }
        // A lobby match opens the arena for its players, and for members watching from the lobby page.
        if (message.type === "LOBBY_MATCH" && (message.payload.players.includes(userId!) || place.current.pathname === "/lobby")) {
          place.current.router.push(`/match/${encodeURIComponent(message.payload.match_id)}`);
        }
        dispatch(message);
      };
      ws.onclose = event => {
        clearTimeout(silence);
        if (disposed) return;
        dispatch({ type: "DISCONNECTED" });
        // Signed out, or replaced by too many tabs: don't fight it.
        if (event.code === 4401 || event.code === 4409 || event.code === 4426) return;
        retry = setTimeout(connect, RETRY_MS[Math.min(attempt++, RETRY_MS.length - 1)]);
      };
    }
    // Defer, so React's development double effect doesn't open two sockets.
    retry = setTimeout(connect, 0);
    return () => {
      disposed = true;
      clearTimeout(retry);
      clearTimeout(silence);
      socket?.close();
    };
  }, [userId]);

  const isOnline = useCallback((id: string) => state.online.has(id), [state.online]);
  const setLobby = useCallback((lobby: Lobby | null) => dispatch({ type: "SET_LOBBY", lobby }), []);
  const dropInvite = useCallback((lobbyId: string) => dispatch({ type: "DROP_INVITE", lobby_id: lobbyId }), []);
  const clearNotice = useCallback(() => dispatch({ type: "CLEAR_NOTICE" }), []);
  const value = useMemo(() => ({ ...state, isOnline, setLobby, dropInvite, clearNotice }), [state, isOnline, setLobby, dropInvite, clearNotice]);
  return <SocialContext.Provider value={value}>{children}</SocialContext.Provider>;
}

export function useSocial(): SocialValue {
  const value = useContext(SocialContext);
  if (!value) throw new Error("useSocial must be used inside SocialProvider");
  return value;
}
