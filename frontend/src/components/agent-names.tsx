"use client";

import { useEffect, useState } from "react";

type Agent = { id: string; name: string; role: string };

export function AgentNames() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/team/agents", { cache: "no-store", signal: controller.signal }).then(async (response) => {
      const data: unknown = await response.json();
      if (!response.ok || !Array.isArray(data)) throw new Error();
      setAgents(data.filter((a): a is Agent => a && typeof a.id === "string" && typeof a.name === "string" && typeof a.role === "string"));
    }).catch(() => { if (!controller.signal.aborted) setMessage("Could not load agent names."); });
    return () => controller.abort();
  }, []);

  async function save(agent: Agent) {
    setBusy(agent.id); setMessage("");
    try {
      const response = await fetch(`/api/team/agents/${agent.id}/name`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: agent.name }),
      });
      if (!response.ok) throw new Error();
      setMessage(`${agent.role} name saved.`);
    } catch { setMessage("Could not save the agent name."); } finally { setBusy(null); }
  }
  return <section className="surface-card profile-card">
    <h2>Trading team names</h2>
    <p>Names apply to your trading agents and their run office.</p>
    <div className="agent-name-grid">{agents.map((agent) => <form key={agent.id} className="agent-name-item" onSubmit={(event) => { event.preventDefault(); void save(agent); }}>
      <label>{agent.role}<input value={agent.name} maxLength={40} required onChange={(event) => setAgents((current) => current.map((a) => a.id === agent.id ? { ...a, name: event.target.value } : a))} /></label>
      <button type="submit" className="office-ghost" disabled={busy !== null || !agent.name.trim()}>Save</button>
    </form>)}</div>
    {message && <p role="status">{message}</p>}
  </section>;
}
