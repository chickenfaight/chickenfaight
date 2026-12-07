"use client";

import { useState, type FormEvent } from "react";
import { ApiError } from "../lib/api";
import { CHICKEN_COLORS, CHICKEN_HATS, CHICKEN_SHAPES, type Chicken as Look } from "../lib/protocol";
import Button from "./button";
import Chicken, { CHICKEN_COLOR_LABEL, CHICKEN_COLOR_SWATCH, CHICKEN_HAT_LABEL, CHICKEN_SHAPE_LABEL } from "./chicken";
import Modal from "./modal";

const input = "mt-1.5 block h-11 w-full rounded-control border border-line-strong bg-inset px-3 text-sm text-ink placeholder:text-ink-faint transition-colors duration-(--duration-fast) hover:border-ink-faint focus-ring";
const option = "flex cursor-pointer items-center justify-center rounded-control border border-line-strong transition-colors duration-(--duration-fast) hover:border-ink-faint has-checked:border-accent has-checked:bg-accent/10 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-(--ink)";

export type ChickenSave = { name: string | null; chicken: Look };

type Props = {
  title: string;
  name: string;
  chicken: Look;
  // A device model's name can be cleared to show the model's own name, given here as the placeholder.
  defaultName?: string;
  onSave: (value: ChickenSave) => Promise<void>;
  onClose: () => void;
};

// Rename a model and dress its chicken. The caller saves; this shows the error if that fails.
export default function ChickenEditor({ title, name: initialName, chicken: initial, defaultName, onSave, onClose }: Props) {
  const [name, setName] = useState(initialName);
  const [chicken, setChicken] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const set = (patch: Partial<Look>) => setChicken(previous => ({ ...previous, ...patch }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    const trimmed = name.trim();
    if (!trimmed && defaultName === undefined) {
      setError("Give it a name.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await onSave({ name: trimmed || null, chicken });
      onClose();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? "Too many changes in a row. Wait a minute." : "Couldn’t save. Try again.");
      setSaving(false);
    }
  }

  return <Modal open title={title} onClose={onClose} busy={saving} closable>
    <form onSubmit={submit} className="mt-4">
      <div className="well flex items-end justify-center py-4"><Chicken chicken={chicken} size={112} /></div>

      <label htmlFor="chicken-name" className="mt-4 block text-sm font-semibold">Name</label>
      <input id="chicken-name" maxLength={64} value={name} onChange={event => setName(event.target.value)} autoComplete="off"
        placeholder={defaultName} className={input} />

      <fieldset className="mt-4">
        <legend className="text-sm font-semibold">Color</legend>
        <div className="mt-1.5 flex flex-wrap gap-2">
          {CHICKEN_COLORS.map(color => <label key={color} title={CHICKEN_COLOR_LABEL[color]} className={`${option} size-9 rounded-full`}>
            <input type="radio" name="chicken-color" value={color} checked={chicken.color === color} onChange={() => set({ color })} className="sr-only" />
            <span aria-hidden="true" className="size-6 rounded-full border border-black/20" style={{ background: CHICKEN_COLOR_SWATCH[color] }} />
            <span className="sr-only">{CHICKEN_COLOR_LABEL[color]}</span>
          </label>)}
        </div>
      </fieldset>

      <fieldset className="mt-4">
        <legend className="text-sm font-semibold">Shape</legend>
        <div className="mt-1.5 grid grid-cols-4 gap-2">
          {CHICKEN_SHAPES.map(shape => <label key={shape} className={`${option} flex-col gap-0.5 py-1.5 text-xs`}>
            <input type="radio" name="chicken-shape" value={shape} checked={chicken.shape === shape} onChange={() => set({ shape })} className="sr-only" />
            <Chicken chicken={{ ...chicken, shape, hat: "none" }} size={36} still />
            {CHICKEN_SHAPE_LABEL[shape]}
          </label>)}
        </div>
      </fieldset>

      <fieldset className="mt-4">
        <legend className="text-sm font-semibold">Hat</legend>
        <div className="mt-1.5 grid grid-cols-4 gap-2">
          {CHICKEN_HATS.map(hat => <label key={hat} className={`${option} flex-col gap-0.5 py-1.5 text-xs`}>
            <input type="radio" name="chicken-hat" value={hat} checked={chicken.hat === hat} onChange={() => set({ hat })} className="sr-only" />
            <Chicken chicken={{ ...chicken, hat }} size={36} still />
            {CHICKEN_HAT_LABEL[hat]}
          </label>)}
        </div>
      </fieldset>

      <p aria-live="polite" className="mt-3 min-h-4 text-xs text-danger">{error}</p>
      <div className="mt-2 flex justify-end gap-2">
        <Button type="button" onClick={onClose} aria-disabled={saving}>Cancel</Button>
        <Button type="submit" variant="primary" aria-disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
      </div>
    </form>
  </Modal>;
}
