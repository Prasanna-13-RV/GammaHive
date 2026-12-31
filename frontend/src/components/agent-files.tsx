"use client";

import { useCallback, useEffect, useState } from "react";

type Spec = { low: number; high: number; default: number; help: string };
type Agent = {
  id: string; name: string; role: string; version: number; provider: string; model: string | null; uses_ai: boolean;
  params: Record<string, number>; spec: Record<string, Spec>; lessons: Array<{ day: string; text: string }>; instructions: string;
};
type Proposal = { id: string; agent_id: string; param: string; old_value: number | null; new_value: number; reason: string };
const isRec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

export function AgentFiles() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [paste, setPaste] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, p] = await Promise.all([fetch("/api/team/agents", { cache: "no-store" }), fetch("/api/team/proposals", { cache: "no-store" })]);
      const ad: unknown = await a.json();
      if (a.ok && Array.isArray(ad)) setAgents(ad as Agent[]);
      else setMessage({ ok: false, text: isRec(ad) && typeof ad.detail === "string" ? ad.detail : "Could not load the agents." });
      const pd: unknown = await p.json();
      if (p.ok && Array.isArray(pd)) setProposals(pd as Proposal[]);
    } catch {
      setMessage({ ok: false, text: "The AI team service could not be reached." });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function post(path: string, body: unknown, okText: string) {
    try {
      const res = await fetch(`/api/team/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data: unknown = await res.json().catch(() => ({}));
      if (res.ok) { setMessage({ ok: true, text: okText }); await load(); return true; }
      setMessage({ ok: false, text: isRec(data) && typeof data.detail === "string" ? data.detail : "That did not work." });
    } catch {
      setMessage({ ok: false, text: "The AI team service could not be reached." });
    }
    return false;
  }

  async function importText(text: string) {
    if (await post("agents/import", { content: text }, "Imported. The team now uses this file.")) setPaste("");
  }
  async function importFile(file: File | undefined) {
    if (!file) return;
    if (file.size > 40_000) { setMessage({ ok: false, text: "That file is too large (limit 40 KB)." }); return; }
    await importText(await file.text());
  }

  return (
    <>
      {message && <p role="status" className={message.ok ? "agent-ok" : "research-error"}>{message.text}</p>}

      <section className="surface-card" aria-label="Import and export">
        <div className="card-heading"><div><span className="eyebrow">SHARE YOUR TEAM</span><h2>Import and export</h2></div>
          <button type="button" className="office-primary" onClick={() => { window.location.href = "/api/team/export"; }}>Export all (.zip)</button></div>
        <p>Each agent is a Markdown file: settings at the top, then its instructions, then the lessons it has learned. Export a file, give it to someone,
          and they can import it here. The app starts using it immediately. Files are checked on import: unknown agents or settings are rejected,
          every number must be within the allowed range, and the hard safety limits in the code apply no matter what a file says.</p>
        <div className="office-controls">
          <label>Import a .md file
            <input type="file" accept=".md,text/markdown,text/plain" onChange={(e) => { void importFile(e.target.files?.[0]); e.target.value = ""; }} />
          </label>
        </div>
        <details className="verdict-details"><summary>Or paste a file&apos;s text</summary>
          <textarea className="agent-paste" value={paste} onChange={(e) => setPaste(e.target.value)} rows={10}
            placeholder={"---\nid: risk\nname: Rhea\nparams:\n  max_leverage: 2\n---\n\n# Instructions\n..."} />
          <button type="button" className="office-primary" disabled={!paste.trim()} onClick={() => void importText(paste)}>Import pasted text</button>
        </details>
        <p className="options-foot">Only AI instructions are free text. Treat a file from someone else like a recipe: read its instructions before you import it.</p>
      </section>

      {proposals.length > 0 && (
        <section className="surface-card" aria-label="Proposed changes">
          <div className="card-heading"><div><span className="eyebrow">WAITING FOR YOU</span><h2>Proposed setting changes</h2></div></div>
          <div className="proposal-list">
            {proposals.map((p) => (
              <div className="proposal" key={p.id}>
                <div><strong>{p.agent_id} · {p.param.replaceAll("_", " ")}: {p.old_value ?? "?"} → {p.new_value}</strong><p>{p.reason}</p></div>
                <div className="session-controls">
                  <button type="button" className="office-primary" onClick={() => void post(`proposals/${p.id}/approve`, {}, "Approved and saved to the agent's file.")}>Approve</button>
                  <button type="button" className="office-ghost" onClick={() => void post(`proposals/${p.id}/reject`, {}, "Rejected.")}>Reject</button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {agents.map((a) => (
        <article className="surface-card agent-card" key={a.id} aria-label={a.name}>
          <div className="card-heading">
            <div><span className="eyebrow">{a.role.toUpperCase()} · {a.uses_ai ? `AI · ${a.provider === "copilot_cli" ? "COPILOT" : a.provider === "gemini" ? "GEMINI" : "CLAUDE"} · ${a.model}` : "CODE, NO AI"} · v{a.version}</span><h2>{a.name} <small>({a.id}.md)</small></h2></div>
            <div className="session-controls">
              <button type="button" className="office-ghost" onClick={() => { window.location.href = `/api/team/agents/${a.id}/export`; }}>Export .md</button>
              <button type="button" className="office-ghost" onClick={() => { if (window.confirm(`Reset ${a.name} to the built-in file? Lessons will be lost.`)) void post(`agents/${a.id}/reset`, {}, `${a.name} was reset.`); }}>Reset</button>
            </div>
          </div>
          <div className="options-table-wrap"><table className="options-table">
            <thead><tr><th>Setting</th><th>Value</th><th>Allowed range</th><th>What it does</th></tr></thead>
            <tbody>{Object.entries(a.spec).map(([k, s]) => (
              <tr key={k}><td>{k.replaceAll("_", " ")}</td><td><b>{a.params[k]}</b></td><td>{s.low} to {s.high}</td><td>{s.help}</td></tr>
            ))}</tbody>
          </table></div>
          <details className="verdict-details"><summary>Instructions</summary><pre className="agent-pre">{a.instructions}</pre></details>
          <details className="verdict-details" open={a.lessons.length > 0}><summary>Lessons learned ({a.lessons.length})</summary>
            {a.lessons.length === 0 ? <p className="pie-empty">None yet.</p> : <ul className="plan-notes">{a.lessons.map((l, i) => <li key={i}><b>{l.day}</b> {l.text}</li>)}</ul>}
          </details>
        </article>
      ))}
    </>
  );
}
