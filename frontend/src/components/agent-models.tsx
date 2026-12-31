"use client";

import { useEffect, useState } from "react";

type Provider = "claude_cli" | "copilot_cli" | "gemini";
type Agent = { id: string; name: string; role: string; provider: Provider; model: string; uses_ai: boolean };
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
      <label>Provider<select value={agent.provider} onChange={(event) => update(agent.id, { provider: event.target.value as Provider, model: "" })}>
        <option value="claude_cli">Claude CLI</option><option value="copilot_cli">Copilot CLI</option><option value="gemini">Gemini</option>
      </select></label>
      <label>Model ID<input required maxLength={41} value={agent.model} onChange={(event) => update(agent.id, { model: event.target.value })} placeholder="Choose from the provider model list" /></label>
      <button className="office-ghost" type="submit" disabled={busy || !agent.model.trim()}>Save selection</button>
    </form>)}</div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
