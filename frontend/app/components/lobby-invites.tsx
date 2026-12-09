"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { displayName, parseLobby, type LobbyInvite } from "../lib/protocol";
import Button from "./button";
import { useSession } from "./providers/session-provider";
import { useSocial } from "./providers/social-provider";

// Invites to custom lobbies, on every signed-in page except the arena: who invited you, Accept, Decline.
export default function LobbyInvites() {
  const { invites } = useSocial();
  const pathname = usePathname();
  if (!invites.length || pathname.startsWith("/match/")) return null;
  return <section aria-label="Lobby invites" className="fixed bottom-4 right-4 z-40 grid w-[min(22rem,calc(100vw-2rem))] gap-2">
    {invites.slice(0, 3).map(invite => <InviteCard key={invite.lobby_id} invite={invite} />)}
  </section>;
}

function InviteCard({ invite }: { invite: LobbyInvite }) {
  const { setLobby, dropInvite } = useSocial();
  const { user } = useSession();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const host = displayName(invite.host);

  async function accept() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      setLobby(parseLobby(await api(`/v1/lobbies/${encodeURIComponent(invite.lobby_id)}/join`, undefined, "POST")));
      dropInvite(invite.lobby_id);
      router.push("/lobby");
    } catch (caught) {
      setError(caught instanceof ApiError && caught.detail ? caught.detail : "Couldn’t join. Try again.");
      setBusy(false);
    }
  }

  async function decline() {
    dropInvite(invite.lobby_id);
    if (!user) return;
    try {
      await api(`/v1/lobbies/${encodeURIComponent(invite.lobby_id)}/invites/${encodeURIComponent(user.id)}`, undefined, "DELETE");
    } catch {
      // The invite expires on its own.
    }
  }

  return <div role="alert" className="panel p-4 shadow-overlay animate-rise">
    <p className="text-sm text-ink"><span className="font-semibold">{host}</span> invited you to a custom lobby
      <span className="text-ink-muted"> · {invite.members} {invite.members === 1 ? "player" : "players"}</span></p>
    {error && <p className="mt-2 text-sm text-danger">{error}</p>}
    <div className="mt-3 flex justify-end gap-2">
      <Button variant="ghost" size="sm" onClick={() => void decline()}>Decline</Button>
      <Button variant="primary" size="sm" aria-disabled={busy} onClick={() => void accept()}>{busy ? "Joining…" : "Join lobby"}</Button>
    </div>
  </div>;
}
