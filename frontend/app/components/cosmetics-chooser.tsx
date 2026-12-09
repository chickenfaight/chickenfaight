"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import { LADDER_LABEL, TIER_LABEL } from "../lib/leagues";
import { parseCosmetics, type Cosmetic, type Cosmetics, type Tier } from "../lib/protocol";
import AvatarFrame from "./avatar-frame";
import Button from "./button";
import ErrorState from "./error-state";
import Modal from "./modal";
import Skeleton from "./skeleton";

type Tab = "title" | "frame";

const TITLE_GROUPS: { label: string; match: (item: Cosmetic) => boolean }[] = [
  { label: "Starter", match: item => item.tier === null },
  { label: `${LADDER_LABEL["cloud-arena"]} ladder`, match: item => item.ladder === "cloud" },
  { label: `${LADDER_LABEL["byom-arena"]} ladder`, match: item => item.ladder === "byom" },
];

function lockedHint(item: Cosmetic): string {
  const tier = TIER_LABEL[item.tier as Tier];
  if (item.kind === "frame") return `Reach ${tier} on either ladder`;
  const ladder = item.ladder === "cloud" ? "provided model" : LADDER_LABEL["byom-arena"];
  return `Reach ${tier} on the ${ladder} ladder`;
}

const option = "relative flex cursor-pointer rounded-inset border border-line bg-inset/60 transition-colors duration-(--duration-fast) hover:border-line-strong has-checked:border-accent has-checked:bg-accent-wash has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink has-disabled:cursor-not-allowed has-disabled:hover:border-line";

// The owner's titles and avatar frames (US9): six of each from the start, more with each new league.
// Unlocked ones stay for good, even after a demotion.
export default function CosmeticsChooser({ name, avatarUrl, league }: { name: string; avatarUrl: string | null; league: Tier | null }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("title");
  const [data, setData] = useState<Cosmetics | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [title, setTitle] = useState<string | null>(null);
  const [frame, setFrame] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    api("/v1/users/me/cosmetics", controller.signal).then(raw => {
      if (controller.signal.aborted) return;
      const parsed = parseCosmetics(raw);
      setData(parsed);
      setTitle(parsed.title);
      setFrame(parsed.frame);
      setFailed(false);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [open, attempt]);

  async function save() {
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      await api("/v1/users/me/cosmetics", undefined, "PUT", { title, frame });
      setOpen(false);
      router.refresh();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 422 ? "That item isn’t unlocked yet." : "Couldn’t save. Try again.");
    } finally {
      setSaving(false);
    }
  }

  const items = data?.items.filter(item => item.kind === tab) ?? [];
  const owned = (kind: Tab) => data?.items.filter(item => item.kind === kind && item.owned).length ?? 0;
  const titleName = data?.items.find(item => item.id === title)?.name ?? null;
  const changed = data !== null && (title !== data.title || frame !== data.frame);

  return <>
    <Button size="sm" aria-haspopup="dialog" onClick={() => { setError(""); setOpen(true); }}>Customize</Button>
    <Modal open={open} busy={saving} onClose={() => setOpen(false)} title="Title and frame" width="lg" closable
      description="Reach a new league to unlock its title and frames. They’re yours to keep.">
      {data === null ? (failed ? <div className="mt-5"><ErrorState compact message="Couldn’t load your titles and frames." onRetry={() => setAttempt(value => value + 1)} /></div>
        : <div className="mt-5"><Skeleton label="Loading titles and frames…" variant="rows" count={4} /></div>) : <>
        <div className="mt-5 flex items-center gap-4 rounded-inset border border-line bg-inset/60 p-3" aria-live="polite">
          <AvatarFrame name={name} url={avatarUrl} size={56} frame={frame} league={league} badgeLabel={false} />
          <div className="min-w-0">
            <p className="eyebrow text-accent-ink">{titleName ?? "No title"}</p>
            <p className="mt-1 truncate font-bold">{name}</p>
          </div>
        </div>

        <div role="group" aria-label="Choose" className="mt-4 flex gap-1 rounded-control border border-line bg-inset p-1">
          {(["title", "frame"] as const).map(kind => <button key={kind} type="button" aria-pressed={tab === kind} onClick={() => setTab(kind)}
            className={`h-10 flex-1 rounded-[calc(var(--radius-control)-4px)] text-sm font-semibold transition-colors duration-(--duration-fast) focus-ring ${tab === kind ? "bg-surface-raised text-ink shadow-button" : "text-ink-muted hover:text-ink"}`}>
            {kind === "title" ? "Titles" : "Frames"} <span className="font-normal text-ink-faint">{owned(kind)}/{data.items.filter(item => item.kind === kind).length}</span>
          </button>)}
        </div>

        {tab === "title" ? <fieldset className="mt-4">
          <legend className="sr-only">Title</legend>
          <label className={`${option} mb-3 items-center px-3 py-2.5 text-sm`}>
            <input type="radio" name="title" className="sr-only" checked={title === null} onChange={() => setTitle(null)} />
            <span className="font-semibold text-ink-muted">No title</span>
          </label>
          {TITLE_GROUPS.map(group => <div key={group.label} className="mb-4">
            <p className="eyebrow mb-2">{group.label}</p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {items.filter(group.match).map(item => <label key={item.id} className={`${option} flex-col px-3 py-2.5 text-sm ${item.owned ? "" : "opacity-45"}`}>
                <input type="radio" name="title" className="sr-only" disabled={!item.owned} checked={title === item.id} onChange={() => setTitle(item.id)} aria-describedby={item.owned ? undefined : `hint-${item.id}`} />
                <span className="font-semibold">{item.name}</span>
                {!item.owned && <span id={`hint-${item.id}`} className="mt-0.5 text-xs text-ink-faint">{lockedHint(item)}</span>}
              </label>)}
            </div>
          </div>)}
        </fieldset> : <fieldset className="mt-4">
          <legend className="sr-only">Frame</legend>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
            {items.map(item => <label key={item.id} className={`${option} flex-col items-center px-1 pb-2 pt-3 text-center text-xs`}>
              <input type="radio" name="frame" className="sr-only" disabled={!item.owned} checked={frame === item.id} onChange={() => setFrame(item.id)} aria-describedby={item.owned ? undefined : `hint-${item.id}`} />
              <span className={item.owned ? "" : "opacity-35 grayscale"}><AvatarFrame name={name} url={avatarUrl} size={44} frame={item.id} /></span>
              <span className="mt-1.5 font-semibold">{item.name}</span>
              {!item.owned && <span id={`hint-${item.id}`} className="sr-only">Locked. {lockedHint(item)}.</span>}
              {!item.owned && <span aria-hidden="true" className="text-ink-faint">Locked</span>}
            </label>)}
          </div>
        </fieldset>}

        {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={() => setOpen(false)} aria-disabled={saving}>Cancel</Button>
          <Button variant="primary" aria-disabled={saving || !changed} onClick={() => { if (changed) void save(); }}>{saving ? "Saving…" : "Save"}</Button>
        </div>
      </>}
    </Modal>
  </>;
}
