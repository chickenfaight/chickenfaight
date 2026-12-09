"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "../lib/api";
import type { ProfileModel } from "../lib/protocol";
import Button from "./button";
import Chicken from "./chicken";
import ChickenEditor, { type ChickenSave } from "./chicken-editor";
import Modal from "./modal";

// A player's BYOM models on their profile, each as its chicken. On your own profile each one also
// has Customize and Remove; the server only lets owners change their models.
export default function ProfileModels({ models, own }: { models: ProfileModel[]; own: boolean }) {
  const router = useRouter();
  const [editing, setEditing] = useState<ProfileModel | null>(null);
  const [removing, setRemoving] = useState<ProfileModel | null>(null);
  const [removeState, setRemoveState] = useState<"idle" | "busy" | "error">("idle");

  async function save(model: ProfileModel, { name, chicken }: ChickenSave) {
    const path = model.kind === "device" ? `/v1/bilc/models/${encodeURIComponent(model.id)}` : `/v1/endpoints/${encodeURIComponent(model.id)}`;
    // An endpoint always has a name; a device model's empty name goes back to the model's own.
    await api(path, undefined, "PATCH", { name: name ?? (model.kind === "endpoint" ? model.name : null), chicken });
    router.refresh();
  }

  // A device model stops being offered (its device is told; Add it again in the BILC app); an endpoint is deleted.
  async function remove() {
    if (!removing || removeState === "busy") return;
    setRemoveState("busy");
    try {
      const path = removing.kind === "device" ? `/v1/bilc/models/${encodeURIComponent(removing.id)}` : `/v1/endpoints/${encodeURIComponent(removing.id)}`;
      await api(path, undefined, "DELETE");
      setRemoving(null);
      setRemoveState("idle");
      router.refresh();
    } catch {
      setRemoveState("error");
    }
  }

  if (models.length === 0) return null;
  return <section aria-labelledby="models-title" className="panel p-panel animate-rise [animation-delay:45ms]">
    <h2 id="models-title" className="text-sm font-bold">Models</h2>
    <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
      {models.map(model => <li key={model.id} className="well flex flex-col items-center px-3 pb-3 pt-4 text-center">
        <Chicken chicken={model.chicken} size={64} />
        <p className="mt-2 w-full wrap-anywhere text-sm font-bold">{model.name}</p>
        <p className="w-full wrap-anywhere font-mono text-xs text-ink-muted">{model.model}</p>
        <p className="mt-0.5 w-full wrap-anywhere text-xs text-ink-faint">{model.kind === "device" ? `on ${model.device_name}` : "API endpoint"}</p>
        {own && <div className="mt-2 flex gap-1">
          <Button size="sm" variant="ghost" className="h-8 px-2" aria-haspopup="dialog" onClick={() => setEditing(model)}>Customize</Button>
          <Button size="sm" variant="ghost" className="h-8 px-2" aria-haspopup="dialog" onClick={() => { setRemoveState("idle"); setRemoving(model); }}>Remove</Button>
        </div>}
      </li>)}
    </ul>

    {editing && <ChickenEditor title="Customize model" chicken={editing.chicken}
      name={editing.kind === "device" && editing.name === editing.model ? "" : editing.name}
      defaultName={editing.kind === "device" ? editing.model : undefined}
      onSave={value => save(editing, value)} onClose={() => setEditing(null)} />}

    <Modal open={removing !== null} busy={removeState === "busy"} onClose={() => setRemoving(null)} width="sm"
      title={`Remove ${removing?.name ?? "model"}?`}
      description={removing?.kind === "device"
        ? `${removing.device_name ?? "Its computer"} stops offering it, here and in the BILC app. It stays downloaded; press Add in the BILC app to offer it again.`
        : "This deletes the saved endpoint and its API key. Debates already played keep their results."}>
      {removeState === "error" && <p role="alert" className="mt-3 text-sm text-danger">Couldn’t remove it. Try again.</p>}
      <div className="mt-6 flex justify-end gap-2">
        <Button autoFocus onClick={() => setRemoving(null)} aria-disabled={removeState === "busy"}>Keep</Button>
        <Button variant="danger" aria-disabled={removeState === "busy"} onClick={() => void remove()}>{removeState === "busy" ? "Removing…" : "Remove"}</Button>
      </div>
    </Modal>
  </section>;
}
