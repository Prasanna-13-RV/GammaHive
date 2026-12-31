"use client";

import { useEffect, useState } from "react";

type Provider = "claude_cli" | "copilot_cli" | "gemini";
type Agent = { id: string; name: string; role: string; provider: Provider; model: string; uses_ai: boolean };
type ModelList = { loading: boolean; models: string[]; error: string | null };
const PROVIDER_PATH: Record<Provider, string> = { claude_cli: "claude", copilot_cli: "copilot", gemini: "gemini" };
function valid(value: unknown): value is Agent {
  if (!value || typeof value !== "object") return false;
  const a = value as Record<string, unknown>;
  return typeof a.id === "string" && typeof a.name === "string" && typeof a.role === "string" &&
    (a.provider === "claude_cli" || a.provider === "copilot_cli" || a.provider === "gemini") &&
    typeof a.model === "string" && a.uses_ai === true;
}

export function AgentModels() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelLists, setModelLists] = useState<Partial<Record<Provider, ModelList>>>({});
  const [checks, setChecks] = useState<Partial<Record<string, string>>>({});
  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/team/agents", { cache: "no-store", signal: controller.signal }).then(async (response) => {
      const data: unknown = await response.json();
      if (!response.ok || !Array.isArray(data)) throw new Error();
      setAgents(data.filter(valid));
    }).catch(() => { if (!controller.signal.aborted) setNotice("Could not load agent models."); });
    return () => controller.abort();
  }, []);

  function update(id: string, patch: Partial<Agent>) {
    setAgents((current) => current.map((a) => a.id === id ? { ...a, ...patch } : a));
    setChecks((current) => ({ ...current, [id]: undefined }));
  }
  async function check(agent: Agent) {
    setBusy(true);
    setChecks((current) => ({ ...current, [agent.id]: "Checking…" }));
    let message = "Could not check the connection.";
    try {
      const response = await fetch(`/api/team/agents/${agent.id}/model/test`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: agent.provider, model: agent.model }),
      });
      const data: unknown = await response.json();
      if (response.ok) message = `Connected. ${agent.model} replied.`;
      else if (data && typeof data === "object" && "detail" in data && typeof data.detail === "string") message = data.detail;
    } catch { /* keep the default message */ }
    setChecks((current) => ({ ...current, [agent.id]: message }));
    setBusy(false);
  }
  async function loadModels(provider: Provider) {
    setModelLists((current) => ({ ...current, [provider]: { loading: true, models: [], error: null } }));
    try {
      const response = await fetch(`/api/providers?provider=${PROVIDER_PATH[provider]}`, { cache: "no-store" });
      const data: unknown = await response.json();
      if (!response.ok || !data || typeof data !== "object" || !("models" in data) ||
          !Array.isArray(data.models) || !data.models.every((model: unknown) => typeof model === "string")) {
        const detail = data && typeof data === "object" && "detail" in data ? data.detail
          : data && typeof data === "object" && "error" in data ? data.error : null;
        throw new Error(typeof detail === "string" ? detail : "Could not load models.");
      }
      const models = data.models.filter((model: unknown): model is string => typeof model === "string" &&
        /^[a-z0-9][a-z0-9.-]{1,40}$/.test(model) &&
        (provider !== "gemini" || model.startsWith("gemini-")));
      setModelLists((current) => ({ ...current, [provider]: { loading: false, models, error: null } }));
    } catch (error) {
      setModelLists((current) => ({ ...current, [provider]: {
        loading: false, models: [], error: error instanceof Error ? error.message : "Could not load models.",
      } }));
    }
  }
  async function save(agent: Agent) {
    setBusy(true); setNotice("");
    try {
      const response = await fetch(`/api/team/agents/${agent.id}/model`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: agent.provider, model: agent.model }),
      });
      const data: unknown = await response.json();
      if (!response.ok) {
        setNotice(data && typeof data === "object" && "detail" in data && typeof data.detail === "string" ? data.detail : "Could not save model.");
        return;
      }
      setNotice(`${agent.role} provider and model saved.`);
    } catch { setNotice("Could not save model."); } finally { setBusy(false); }
  }
  return <section className="surface-card provider-routing">
    <span className="eyebrow">YOUR TEAM · MODEL ROUTING</span>
    <h2>Choose who powers each agent</h2>
    <p>The strategist also powers coin AI reviews. Agent prompts may contain account or trading details. Only the provider you select receives the request.</p>
    <p className="research-limitation">Gemini charges are not reported by its API and are excluded from the dollar budget. Calls still count toward the run&apos;s call limit; check Google billing.</p>
    <div className="provider-agent-grid">{agents.map((agent) => <form key={agent.id} className="provider-agent" onSubmit={(event) => { event.preventDefault(); void save(agent); }}>
      <strong>{agent.name} <small>· {agent.role}</small></strong>
      <label>Provider<select value={agent.provider} onChange={(event) => {
        const provider = event.target.value as Provider;
        update(agent.id, { provider, model: provider === "copilot_cli" ? "auto" : "" });
        if (!modelLists[provider] || modelLists[provider]?.error) void loadModels(provider);
      }}>
        <option value="claude_cli">Claude CLI</option><option value="copilot_cli">Copilot CLI</option><option value="gemini">Gemini</option>
      </select></label>
      <label>Model ID<input required maxLength={41} list={`models-${agent.id}`} value={agent.model}
        onChange={(event) => update(agent.id, { model: event.target.value })} placeholder="Choose or enter a model ID" /></label>
      <datalist id={`models-${agent.id}`}>{modelLists[agent.provider]?.models.map((model) => <option key={model} value={model} />)}</datalist>
      {!agent.model.trim() && <small>Choose or enter a model ID to enable Save selection.</small>}
      {modelLists[agent.provider]?.loading && <small role="status">Loading available models…</small>}
      {modelLists[agent.provider]?.error && <small role="status">{modelLists[agent.provider]?.error} Enter a model ID manually or check the provider connection above.</small>}
      <button className="office-ghost" type="button" disabled={busy || !agent.model.trim()} onClick={() => void check(agent)}>Check connection</button>
      {checks[agent.id] && <small role="status">{checks[agent.id]}</small>}
      <button className="office-ghost" type="submit" disabled={busy || !agent.model.trim()}>Save selection</button>
    </form>)}</div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
