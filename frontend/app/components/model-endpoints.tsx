"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { MAX_ENDPOINTS, PROVIDERS } from "../lib/endpoints";
import { parseEndpoint, parseEndpointCheck, parseEndpoints, type EndpointCheck, type ModelEndpoint } from "../lib/protocol";
import Button from "./button";
import Chicken from "./chicken";
import ChickenEditor, { type ChickenSave } from "./chicken-editor";
import EmptyState from "./empty-state";
import ErrorState from "./error-state";
import Modal from "./modal";
import Skeleton from "./skeleton";

// Saved OpenAI-compatible endpoints for the BYOM arena (BYOK, US15). The API key is write-only: the
// server encrypts it and never returns it, so this page can only replace or remove it.

// The server's check waits up to 20 seconds on the player's own server.
const CHECK_TIMEOUT_MS = 25000;

type Form = { name: string; base_url: string; model: string; api_key: string; removeKey: boolean };
const EMPTY: Form = { name: "", base_url: "", model: "", api_key: "", removeKey: false };

function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return "Couldn’t reach the server. Try again.";
  switch (error.code) {
    case "ENDPOINT_INVALID": return error.detail ?? "Check the fields and try again.";
    case "ENDPOINT_KEY_REQUIRED": return "Enter the API key again. A saved key is only ever sent to the URL it was saved with.";
    case "ENDPOINT_LIMIT": return `You can save up to ${MAX_ENDPOINTS} endpoints. Delete one first.`;
    case "BYOK_UNAVAILABLE": return "Saving API keys isn’t available on this server right now.";
    case "NOT_FOUND": return "That endpoint no longer exists.";
  }
  if (error.status === 429) return "Too many changes in a row. Wait a minute and try again.";
  if (error.status === 422) return "Check the fields and try again.";
  return "Couldn’t save. Try again.";
}

function checkLabel(endpoint: ModelEndpoint): { text: string; tone: string } {
  if (endpoint.last_test_ok === true) return { text: "Last check passed", tone: "border-win/35 bg-win/10 text-win" };
  if (endpoint.last_test_ok === false) return { text: "Last check failed", tone: "border-loss/35 bg-loss/10 text-loss" };
  return { text: "Not checked yet", tone: "border-line-strong text-ink-faint" };
}

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: React.ReactNode }) {
  return <div className="mt-4">
    <label htmlFor={id} className="block text-sm font-semibold">{label}</label>
    {children}
    {hint && <p id={`${id}-hint`} className="mt-1.5 text-xs text-ink-muted">{hint}</p>}
  </div>;
}

const input = "mt-1.5 block h-11 w-full rounded-control border border-line-strong bg-inset px-3 text-sm text-ink placeholder:text-ink-faint transition-colors duration-(--duration-fast) hover:border-ink-faint focus-ring";

function EndpointForm({ editing, onSaved, onCancel }: { editing: ModelEndpoint | null; onSaved: (endpoint: ModelEndpoint) => void; onCancel: () => void }) {
  const [form, setForm] = useState<Form>(editing ? { name: editing.name, base_url: editing.base_url, model: editing.model, api_key: "", removeKey: false } : EMPTY);
  const [provider, setProvider] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const set = (patch: Partial<Form>) => setForm(previous => ({ ...previous, ...patch }));
  const example = PROVIDERS.find(item => item.name === provider)?.model ?? "the model’s exact ID";
  const urlChanged = editing !== null && form.base_url.trim().replace(/\/+$/, "") !== editing.base_url;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    const key = form.api_key.trim();
    let body: Record<string, string | null>;
    if (editing) {
      body = {};
      if (form.name !== editing.name) body.name = form.name;
      if (form.base_url !== editing.base_url) body.base_url = form.base_url;
      if (form.model !== editing.model) body.model = form.model;
      if (key) body.api_key = key;
      else if (form.removeKey) body.api_key = null;
    } else {
      body = { name: form.name, base_url: form.base_url, model: form.model, ...(key ? { api_key: key } : {}) };
    }
    try {
      const saved = parseEndpoint(await api(editing ? `/v1/endpoints/${editing.id}` : "/v1/endpoints", undefined, editing ? "PATCH" : "POST", body));
      // The key leaves page memory as soon as it's saved.
      setForm(EMPTY);
      onSaved(saved);
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  return <form method="post" onSubmit={event => void submit(event)} className="mt-2">
    {!editing && <fieldset className="mt-4">
      <legend className="text-sm font-semibold">Provider</legend>
      <div className="mt-2 flex flex-wrap gap-2">
        {PROVIDERS.map(item => <Button key={item.name} size="sm" variant={provider === item.name ? "secondary" : "ghost"} aria-pressed={provider === item.name}
          onClick={() => { setProvider(item.name); set({ base_url: item.url, name: form.name || item.name }); }}>{item.name}</Button>)}
        <Button size="sm" variant={provider === "custom" ? "secondary" : "ghost"} aria-pressed={provider === "custom"} onClick={() => { setProvider("custom"); set({ base_url: "" }); }}>Other</Button>
      </div>
    </fieldset>}
    <Field id="endpoint-name" label="Name" hint="Shown to you and your opponent, like “My Llama”.">
      <input id="endpoint-name" required maxLength={64} value={form.name} onChange={event => set({ name: event.target.value })} autoComplete="off" aria-describedby="endpoint-name-hint" className={input} />
    </Field>
    <Field id="endpoint-url" label="Base URL" hint="The OpenAI-compatible address, usually ending in /v1. Public HTTPS only.">
      <input id="endpoint-url" type="url" required maxLength={512} inputMode="url" spellCheck={false} value={form.base_url} onChange={event => set({ base_url: event.target.value })}
        placeholder="https://api.example.com/v1" autoComplete="off" aria-describedby="endpoint-url-hint" className={`${input} font-mono`} />
    </Field>
    <Field id="endpoint-model" label="Model ID" hint={`Exactly as your provider lists it, for example ${example}.`}>
      <input id="endpoint-model" required maxLength={200} spellCheck={false} value={form.model} onChange={event => set({ model: event.target.value })} autoComplete="off" aria-describedby="endpoint-model-hint" className={`${input} font-mono`} />
    </Field>
    <Field id="endpoint-key" label={editing?.has_key ? "Replace API key" : "API key"}
      hint={editing?.has_key ? (urlChanged ? "You changed the URL, so enter the key again." : "Leave blank to keep the saved key. It can’t be shown again.") : "Optional for servers without a key. Encrypted on our server and never shown again."}>
      <input id="endpoint-key" type="password" maxLength={512} spellCheck={false} value={form.api_key} onChange={event => set({ api_key: event.target.value, removeKey: false })}
        placeholder={editing?.has_key ? "Saved key kept" : "sk-…"} autoComplete="off" aria-describedby="endpoint-key-hint" className={`${input} font-mono`} />
    </Field>
    {editing?.has_key && <label className="mt-3 flex items-center gap-2 text-sm text-ink-muted">
      <input type="checkbox" checked={form.removeKey} disabled={form.api_key.length > 0} onChange={event => set({ removeKey: event.target.checked })} className="size-4 accent-(--accent)" />
      Remove the saved key
    </label>}
    {error && <p role="alert" className="mt-4 text-sm text-danger">{error}</p>}
    <div className="mt-6 flex justify-end gap-2">
      <Button onClick={onCancel} aria-disabled={saving}>Cancel</Button>
      <Button type="submit" variant="primary" aria-disabled={saving}>{saving ? "Saving…" : "Save and test"}</Button>
    </div>
  </form>;
}

export default function ModelEndpoints() {
  const [endpoints, setEndpoints] = useState<ModelEndpoint[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [editing, setEditing] = useState<ModelEndpoint | "new" | null>(null);
  const [deleting, setDeleting] = useState<ModelEndpoint | null>(null);
  const [dressing, setDressing] = useState<ModelEndpoint | null>(null);
  const [deleteState, setDeleteState] = useState<"idle" | "busy" | "error">("idle");
  const [checks, setChecks] = useState<Record<string, EndpointCheck | "checking">>({});

  useEffect(() => {
    const controller = new AbortController();
    api("/v1/endpoints", controller.signal).then(data => {
      if (controller.signal.aborted) return;
      setEndpoints(parseEndpoints(data));
      setFailed(false);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [attempt]);

  async function check(endpoint: ModelEndpoint) {
    if (checks[endpoint.id] === "checking") return;
    setChecks(previous => ({ ...previous, [endpoint.id]: "checking" }));
    let result: EndpointCheck;
    try {
      result = parseEndpointCheck(await api(`/v1/endpoints/${endpoint.id}/test`, undefined, "POST", undefined, CHECK_TIMEOUT_MS));
    } catch (err) {
      result = { ok: false, code: null, latency_ms: null,
        detail: err instanceof ApiError && err.status === 429 ? "Too many checks in a row. Wait a minute and try again." : "The check didn’t finish. Try again." };
    }
    setChecks(previous => ({ ...previous, [endpoint.id]: result }));
    if (result.code !== null || result.ok) {
      setEndpoints(previous => previous?.map(item => item.id === endpoint.id ? { ...item, last_test_ok: result.ok, last_tested_at: new Date().toISOString() } : item) ?? null);
    }
  }

  function saved(endpoint: ModelEndpoint) {
    setEditing(null);
    setEndpoints(previous => previous?.some(item => item.id === endpoint.id)
      ? previous.map(item => item.id === endpoint.id ? endpoint : item) : [...(previous ?? []), endpoint]);
    void check(endpoint);
  }

  async function remove() {
    if (!deleting || deleteState === "busy") return;
    setDeleteState("busy");
    try {
      await api(`/v1/endpoints/${deleting.id}`, undefined, "DELETE");
      setEndpoints(previous => previous?.filter(item => item.id !== deleting.id) ?? null);
      setDeleting(null);
      setDeleteState("idle");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setEndpoints(previous => previous?.filter(item => item.id !== deleting.id) ?? null);
        setDeleting(null);
        setDeleteState("idle");
      } else setDeleteState("error");
    }
  }

  async function saveLook(endpoint: ModelEndpoint, { name, chicken }: ChickenSave) {
    const updated = parseEndpoint(await api(`/v1/endpoints/${encodeURIComponent(endpoint.id)}`, undefined, "PATCH", { name, chicken }));
    setEndpoints(previous => previous?.map(item => item.id === updated.id ? updated : item) ?? null);
  }

  const full = (endpoints?.length ?? 0) >= MAX_ENDPOINTS;
  const current = editing === "new" ? null : editing;
  return <section aria-labelledby="endpoints-title" className="panel p-panel">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 id="endpoints-title" className="text-lg font-bold">Your endpoints</h2>
        {endpoints && <p className="text-sm text-ink-muted">{endpoints.length} of {MAX_ENDPOINTS} saved. Only you can see these.</p>}
        {endpoints && endpoints.length > 0 && <p className="text-sm text-ink-muted">A connection check verifies one short reply. The endpoint can still fail during a debate.</p>}
      </div>
      {endpoints && endpoints.length > 0 && <Button variant="primary" aria-haspopup="dialog" aria-disabled={full} onClick={() => { if (!full) setEditing("new"); }}>Add endpoint</Button>}
    </div>

    <div className="mt-5">
      {endpoints === null ? (failed ? <ErrorState message="Couldn’t load your endpoints." onRetry={() => setAttempt(value => value + 1)} />
        : <Skeleton label="Loading your endpoints…" variant="rows" count={2} />)
        : endpoints.length === 0 ? <EmptyState title="No endpoints yet." action={<Button variant="primary" aria-haspopup="dialog" onClick={() => setEditing("new")}>Add endpoint</Button>}>
            Connect a model from any OpenAI-compatible provider with your own API key, then pick it in the BYOM arena.
          </EmptyState>
        : <ul className="flex flex-col gap-3">
          {endpoints.map(endpoint => {
            const status = checkLabel(endpoint);
            const result = checks[endpoint.id];
            return <li key={endpoint.id} className="well p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex min-w-0 items-start gap-3">
                <Chicken chicken={endpoint.chicken} size={48} />
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="font-bold">{endpoint.name}</span>
                    <span className={`rounded-control border px-2 py-0.5 text-xs font-semibold ${status.tone}`}>{status.text}</span>
                  </p>
                  <p className="mt-1 wrap-anywhere font-mono text-sm">{endpoint.model}</p>
                  <p className="mt-0.5 wrap-anywhere font-mono text-xs text-ink-faint">{endpoint.base_url}</p>
                  <p className="mt-1 text-xs text-ink-muted">{endpoint.has_key ? "API key saved (hidden)" : "No API key"}</p>
                </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" aria-disabled={result === "checking"} onClick={() => void check(endpoint)}>{result === "checking" ? "Testing…" : "Test connection"}</Button>
                  <Button size="sm" variant="ghost" aria-haspopup="dialog" onClick={() => setDressing(endpoint)}>Customize</Button>
                  <Button size="sm" variant="ghost" aria-haspopup="dialog" onClick={() => setEditing(endpoint)}>Edit</Button>
                  <Button size="sm" variant="ghost" aria-haspopup="dialog" onClick={() => { setDeleteState("idle"); setDeleting(endpoint); }}>Delete</Button>
                </div>
              </div>
              <p role="status" className={`text-sm ${result && result !== "checking" ? `mt-3 ${result.ok ? "text-win" : "text-danger"}` : "text-ink-muted"}`}>
                {result === "checking" ? <span className="mt-3 block">Asking the model for a short reply…</span>
                  : result ? <>{result.detail}{result.latency_ms !== null && result.ok ? ` (${(result.latency_ms / 1000).toFixed(1)} s)` : ""}</> : null}
              </p>
            </li>;
          })}
        </ul>}
    </div>

    <Modal open={editing !== null} onClose={() => setEditing(null)} title={current ? `Edit ${current.name}` : "Add an endpoint"} closable
      description="Any server that speaks the OpenAI chat completions API works.">
      <EndpointForm key={current?.id ?? "new"} editing={current} onSaved={saved} onCancel={() => setEditing(null)} />
      <p className="mt-5 border-t border-line pt-4 text-xs leading-relaxed text-ink-faint">
        Your key is encrypted before it’s stored and is only ever sent to this URL. Nobody can view it, you included; you can replace or remove it. A key with a spending limit is a good idea.
      </p>
    </Modal>

    {dressing && <ChickenEditor title="Customize endpoint" name={dressing.name} chicken={dressing.chicken}
      onSave={value => saveLook(dressing, value)} onClose={() => setDressing(null)} />}

    <Modal open={deleting !== null} busy={deleteState === "busy"} onClose={() => setDeleting(null)} title={`Delete ${deleting?.name ?? "endpoint"}?`} width="sm"
      description="Its saved API key is deleted with it. Debates already played keep their results.">
      {deleteState === "error" && <p role="alert" className="mt-3 text-sm text-danger">Couldn’t delete it. Try again.</p>}
      <div className="mt-6 flex justify-end gap-2">
        <Button autoFocus onClick={() => setDeleting(null)} aria-disabled={deleteState === "busy"}>Keep</Button>
        <Button variant="danger" aria-disabled={deleteState === "busy"} onClick={() => void remove()}>{deleteState === "busy" ? "Deleting…" : "Delete endpoint"}</Button>
      </div>
    </Modal>
  </section>;
}
