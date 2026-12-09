import { DEFAULT_GAME, type GameOption } from "./protocol";

// The game last chosen in the lobby, remembered in this browser.
// Storage can be unavailable (private mode, blocked site data), so every access is guarded.
const KEY = "chickenfaight.selected-game";

export function saveSelectedGame(id: string): void {
  try { localStorage.setItem(KEY, id); } catch { /* not remembered; harmless */ }
}

// The remembered game if it's still offered, else Debate (or the first game).
export function preferredGame(games: GameOption[], current = ""): string {
  let stored: string | null = null;
  try { stored = localStorage.getItem(KEY); } catch { /* fall through */ }
  const available = (id: string | null) => games.some((game) => game.id === id);
  if (available(current)) return current;
  if (available(stored)) return stored!;
  return games.find((game) => game.id === DEFAULT_GAME)?.id ?? games[0]?.id ?? DEFAULT_GAME;
}
