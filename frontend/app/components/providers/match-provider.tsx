"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, type ReactNode } from "react";
import { backendUrl } from "../../lib/auth";
import { DEFAULT_GAME, parseMatchMessage, type ArenaPlayer, type AsyncRole, type ArenaResult, type ArenaTopic, type MatchChallenge, type MatchMessage, type Round, type Side } from "../../lib/protocol";

// How far each side's model has got in a round: characters so far (never the text), whether it's
// finished, and a counter that ticks on every update so the chicken can peck.
export type Progress = { chars: number; done: boolean; ticks: number };
type RoundProgress = Record<Side, Progress>;
const NO_PROGRESS: RoundProgress = { pro: { chars: 0, done: false, ticks: 0 }, con: { chars: 0, done: false, ticks: 0 } };

// submitted: an asynchronous challenge was posted; nothing is played now (PROTOCOL.md, "Asynchronous challenges").
export type MatchPhase = "connecting" | "choosing" | "introducing" | "prompting" | "writing" | "revealed" | "judging" | "completed" | "submitted";
type State = {
  // writing: models are writing `round`; revealed: `round` is typing out, then a short pause until `pauseEnds`.
  phase: MatchPhase;
  game: string;
  round: Round;
  topic: ArenaTopic | null;
  model_display_name: string | null;
  side: Side | null;
  // A custom lobby member watching (PROTOCOL.md, "Spectators"), and whether the match is an unranked custom one.
  spectating: boolean;
  custom: boolean;
  deadline: string | null;
  pickPending: boolean;
  promptClosed: boolean;
  challenge: MatchChallenge | null;
  // Both players for the face-off; empty if the server didn't say.
  participants: ArenaPlayer[];
  // Sides whose prompt is in (PLAYER_READY), and the custom lobby host's judge model if they picked one.
  ready: Side[];
  judge: { name: string; model: string } | null;
  prompt: string | null;
  progress: Record<Round, RoundProgress>;
  revealed: Record<Round, Record<Side, string> | null>;
  pauseEnds: string | null;
  result: ArenaResult | null;
  error: string;
  connected: boolean;
  disconnected: boolean;
  // "host" while posting an asynchronous challenge, "guest" when answering one.
  asyncRole: AsyncRole | null;
  // When a posted challenge expires unanswered.
  expiresAt: string | null;
};
type Action = MatchMessage | { type: "CONNECTED" | "CHOICE_SENT" | "PAUSE_OVER" } | { type: "SUBMITTED"; prompt: string } | { type: "DISCONNECTED"; message: string };
const initialState: State = { phase: "connecting", game: DEFAULT_GAME, round: "opening", topic: null, model_display_name: null, side: null, spectating: false, custom: false, deadline: null, pickPending: false, promptClosed: false, challenge: null, participants: [], ready: [], judge: null, prompt: null,
  progress: { opening: NO_PROGRESS, rebuttal: NO_PROGRESS }, revealed: { opening: null, rebuttal: null }, pauseEnds: null,
  result: null, error: "", connected: false, disconnected: false, asyncRole: null, expiresAt: null };

// Errors meaning the prompt wasn't accepted, so the player can edit and resubmit.
const REJECTED_PROMPT = ["PROMPT_TOO_LONG", "BAD_MESSAGE", "PROMPT_BREAKS_CHALLENGE", "PROMPT_WINDOW_NOT_OPEN"];
const REJECTED_CHOICE = ["BAD_MESSAGE", "SIDE_SELECTION_NOT_OPEN"];

function reducer(state: State, action: Action): State {
  if (state.phase === "completed" || state.phase === "submitted") return state;
  switch (action.type) {
    case "CONNECTED": return { ...state, connected: true };
    case "SIDE_SELECTION_OPEN": {
      if (state.phase !== "connecting") return state;
      const { game, model_display_name, topic, deadline, spectating, custom } = action.payload;
      return { ...state, game, model_display_name, topic, deadline, spectating, custom, phase: "choosing", error: "" };
    }
    case "CHOICE_SENT": return state.phase === "choosing" ? { ...state, pickPending: true, error: "" } : state;
    case "MATCH_INTRO": case "MATCH_STATE": {
      if (state.phase !== "connecting" && state.phase !== "choosing"
        && !(action.type === "MATCH_STATE" && state.phase === "introducing")) return state;
      const { game, model_display_name, topic, you, spectating, custom, deadline, challenge, participants, judge } = action.payload;
      const ready = [...new Set([...state.ready, ...action.payload.ready])];
      return { ...state, game, model_display_name, topic, side: you, spectating, custom, deadline, challenge, participants, ready, judge, asyncRole: action.payload.async,
        phase: action.type === "MATCH_INTRO" ? "introducing" : "prompting", pickPending: false, error: "" };
    }
    case "SUBMITTED": return { ...state, prompt: action.prompt, phase: "writing", round: "opening", error: "" };
    case "PLAYER_READY": {
      const { side, deadline } = action.payload;
      const ready = state.ready.includes(side) ? state.ready : [...state.ready, side];
      // Keep the new deadline even if our own submission is in flight and may be rejected.
      if (state.side && side !== state.side && deadline && state.deadline
        && (state.phase === "prompting" || state.phase === "writing")
        && Date.parse(deadline) < Date.parse(state.deadline)) {
        return { ...state, ready, deadline };
      }
      return ready === state.ready ? state : { ...state, ready };
    }
    case "TURN_PROGRESS": {
      const { side, phase, chars, done } = action.payload;
      const previous = state.progress[phase][side];
      // The responses are written while the openings show; their progress appears after the pause.
      return { ...state, progress: { ...state.progress, [phase]: { ...state.progress[phase], [side]: { chars, done, ticks: previous.ticks + 1 } } } };
    }
    case "ROUND_REVEAL": {
      const { phase, turns, deadline } = action.payload;
      return { ...state, phase: "revealed", round: phase, revealed: { ...state.revealed, [phase]: turns }, pauseEnds: deadline, error: "" };
    }
    // The pause is over and the responses aren't ready yet: show them being written. (After the
    // responses, the server's JUDGING follows.)
    case "PAUSE_OVER": return state.phase === "revealed" && state.round === "opening" ? { ...state, phase: "writing", round: "rebuttal", pauseEnds: null } : state;
    case "JUDGING": return { ...state, phase: "judging", pauseEnds: null };
    case "MATCH_RESULT": return { ...state, result: action.payload, phase: "completed", error: "" };
    case "ASYNC_SUBMITTED": return { ...state, phase: "submitted", expiresAt: action.payload.expires_at, error: "" };
    case "DISCONNECTED": return { ...state, error: action.message, connected: false, disconnected: true };
    case "ERROR": {
      if (state.phase === "choosing" && REJECTED_CHOICE.includes(action.payload.code)) {
        return { ...state, error: action.payload.message, pickPending: false };
      }
      const promptClosed = action.payload.code === "PROMPT_DEADLINE_PASSED";
      const rejected = state.phase === "writing" && state.round === "opening" && !state.progress.opening[state.side ?? "pro"].chars
        && (promptClosed || REJECTED_PROMPT.includes(action.payload.code));
      return { ...state, error: action.payload.message, ...(rejected ? { phase: "prompting" as const, prompt: null, promptClosed } : {}) };
    }
    default: return state;
  }
}

const RESIGN_TIMEOUT_MS = 3000;
const PAUSE_GRACE_MS = 500;

type ResignOutcome = "result" | "judging" | "unconfirmed" | "disposed";
type MatchValue = { state: State; chooseSide: (side: Side) => void; submitPrompt: (prompt: string) => boolean; resign: () => Promise<ResignOutcome> };
const MatchContext = createContext<MatchValue | null>(null);

export function MatchProvider({ matchId, children }: { matchId: string; children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const socket = useRef<WebSocket | null>(null);
  const pickSent = useRef(false);
  const submitted = useRef(false);
  const settleResign = useRef<((outcome: ResignOutcome) => void) | null>(null);

  useEffect(() => {
    let disposed = false;
    let completed = false;
    let heartbeatTimer: ReturnType<typeof setTimeout>;
    // Defer connection so React's development effect check doesn't briefly join a match.
    const timer = setTimeout(() => {
      const url = new URL(`${backendUrl}/v1/game/${encodeURIComponent(matchId)}/ws`);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(url);
      socket.current = ws;
      function watchHeartbeat() {
        clearTimeout(heartbeatTimer);
        heartbeatTimer = setTimeout(() => ws.close(), 45000);
      }
      ws.onopen = () => {
        if (disposed) return;
        ws.send(JSON.stringify({ type: "JOIN", payload: { protocol_version: 1 } }));
        dispatch({ type: "CONNECTED" });
        watchHeartbeat();
      };
      ws.onmessage = event => {
        if (disposed) return;
        watchHeartbeat();
        try {
          const message = parseMatchMessage(event.data);
          if (message.type === "HEARTBEAT") { ws.send(JSON.stringify(message)); return; }
          if (message.type === "MATCH_RESULT" || message.type === "ASYNC_SUBMITTED") {
            completed = true;
            settleResign.current?.("result");
          }
          // Judging started before the server accepted a surrender.
          if (message.type === "JUDGING") settleResign.current?.("judging");
          if (message.type === "ERROR" && REJECTED_PROMPT.includes(message.payload.code)) submitted.current = false;
          if (message.type === "ERROR" && REJECTED_CHOICE.includes(message.payload.code)) pickSent.current = false;
          dispatch(message);
        } catch {
          dispatch({ type: "DISCONNECTED", message: "Couldn’t read the debate update. Return to the lobby to try again." });
          ws.close();
        }
      };
      ws.onclose = () => {
        clearTimeout(heartbeatTimer);
        if (disposed || completed) return;
        settleResign.current?.("unconfirmed");
        dispatch({ type: "DISCONNECTED", message: "This debate is unavailable or the connection was lost. Return to the lobby to try again." });
      };
      ws.onerror = () => {
        if (!disposed && !completed) dispatch({ type: "DISCONNECTED", message: "Couldn’t connect to this debate. Check that you’re signed in and assigned to this arena." });
      };
    }, 0);
    return () => {
      disposed = true;
      clearTimeout(timer);
      clearTimeout(heartbeatTimer);
      settleResign.current?.("disposed");
      socket.current?.close();
      socket.current = null;
    };
  }, [matchId]);

  const chooseSide = useCallback((side: Side) => {
    if (state.phase !== "choosing" || state.disconnected || pickSent.current || socket.current?.readyState !== WebSocket.OPEN) return;
    socket.current.send(JSON.stringify({ type: "CHOOSE_SIDE", payload: { side } }));
    pickSent.current = true;
    dispatch({ type: "CHOICE_SENT" });
  }, [state.phase, state.disconnected]);

  const submitPrompt = useCallback((prompt: string) => {
    if (state.phase !== "prompting" || state.disconnected || state.promptClosed || submitted.current
      || socket.current?.readyState !== WebSocket.OPEN || !prompt.trim() || prompt.length > 2000) return false;
    socket.current.send(JSON.stringify({ type: "SUBMIT_PROMPT", payload: { prompt } }));
    submitted.current = true;
    dispatch({ type: "SUBMITTED", prompt });
    return true;
  }, [state.phase, state.disconnected, state.promptClosed]);
  // The server reveals finished responses right at the end of the pause; this grace keeps the
  // writing view from flashing up first.
  useEffect(() => {
    if (state.phase !== "revealed" || state.round !== "opening" || !state.pauseEnds) return;
    const timer = setTimeout(() => dispatch({ type: "PAUSE_OVER" }), Math.max(0, Date.parse(state.pauseEnds) - Date.now()) + PAUSE_GRACE_MS);
    return () => clearTimeout(timer);
  }, [state.phase, state.round, state.pauseEnds]);
  const resign = useCallback(() => new Promise<ResignOutcome>((resolve) => {
    const ws = socket.current;
    if (ws?.readyState !== WebSocket.OPEN || settleResign.current) { resolve("unconfirmed"); return; }
    const timer = setTimeout(() => done("unconfirmed"), RESIGN_TIMEOUT_MS);
    function done(outcome: ResignOutcome) {
      clearTimeout(timer);
      settleResign.current = null;
      resolve(outcome);
    }
    settleResign.current = done;
    try {
      ws.send(JSON.stringify({ type: "RESIGN", payload: {} }));
    } catch {
      done("unconfirmed");
    }
  }), []);
  const value = useMemo(() => ({ state, chooseSide, submitPrompt, resign }), [state, chooseSide, submitPrompt, resign]);
  return <MatchContext.Provider value={value}>{children}</MatchContext.Provider>;
}

export function useMatch() {
  const context = useContext(MatchContext);
  if (!context) throw new Error("useMatch requires MatchProvider");
  return context;
}
