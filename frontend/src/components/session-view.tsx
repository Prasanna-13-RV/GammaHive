"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Desk, type AgentLook, type AgentState, type Walk } from "@/components/ai-office";
import { PaperTrading } from "@/components/paper-trading";

type Usage = { calls: number; skipped: number; input_tokens: number; output_tokens: number; cost_usd: number; unpriced_calls?: number };
type Session = {
  id: string; status: "running" | "paused" | "stopped"; cycles: number; note: string | null; usage: Usage;
  created_at: string;
  summary?: { own_paper_account: boolean; starting_usdt: number | null; equity_usdt: number | null; return_pct: number | null; equity_in_currency: number | null };
  config: { name?: string; currency?: "USDT" | "INR"; fx_inr_per_usdt?: number | null; margin_currency?: "USDT" | "INR"; interval_minutes: number; max_ai_cost_usd: number; pinned: string[]; restrict_to_pinned?: boolean; mode?: "paper" | "live_assist"; goal?: { start_amount: number; target_amount: number; deadline: string; rating: string } | null };
  last_cycle_at: string | null; next_cycle_at: string | null;
};
type EventRow = { id: number; at: string; kind: string; agent: string | null; text: string; data: Record<string, unknown> | null };
type Proposal = { id: string; agent_id: string; param: string; old_value: number | null; new_value: number; reason: string };

const TEAM: AgentLook[] = [
  { id: "scout", name: "Sasha", role: "Scout", shirt: "#587b99", hair: "#8a5a3b", skin: "#f5d0b0" },
  { id: "strategist", name: "Vince", role: "Strategist (AI)", shirt: "#b0604a", hair: "#222222", skin: "#f5d0b0" },
  { id: "risk", name: "Rhea", role: "Risk manager", shirt: "#4d8069", hair: "#1f1f26", skin: "#d9a67e" },
  { id: "trader", name: "Toby", role: "Trader (paper)", shirt: "#c08a2e", hair: "#3d2a1c", skin: "#e8b995" },
  { id: "reviewer", name: "Rafa", role: "Reviewer (AI)", shirt: "#71619d", hair: "#d8d8e0", skin: "#f1c9a5" },
];
const DEFAULT_NAMES: Record<string, string> = { ...Object.fromEntries(TEAM.map((a) => [a.id, a.name])), orchestrator: "The desk", user: "You" };
const isRec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const usd = (v: number, d = 2) => `${v < 0 ? "−" : "+"}${Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })}`;

function groupCycles(events: EventRow[]): Array<{ label: string; rows: EventRow[] }> {
  const groups: Array<{ label: string; rows: EventRow[] }> = [];
  let rows: EventRow[] = [];
  for (const event of events) {
    if (event.kind !== "status") rows.push(event);
    if (event.kind === "cycle") {
      groups.push({ label: event.text.match(/^Cycle \d+/)?.[0] ?? "Completed cycle", rows });
      rows = [];
    }
  }
  if (rows.length) groups.push({ label: "Recent activity", rows });
  return groups.reverse();
}

async function api(path: string, method: "GET" | "POST" | "DELETE" = "GET", body?: Record<string, unknown>): Promise<{ ok: boolean; data: unknown }> {
  try {
    const res = await fetch(`/api/team/${path}`, { method, cache: "no-store", headers: method === "POST" ? { "Content-Type": "application/json" } : undefined, body: method === "POST" ? JSON.stringify(body ?? {}) : undefined });
    return { ok: res.ok, data: await res.json().catch(() => null) };
  } catch {
    return { ok: false, data: null };
  }
}

export function SessionView({ id }: { id: string }) {
  const router = useRouter();
  const [session, setSession] = useState<Session | null>(null);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [agents, setAgents] = useState<Record<string, { state: AgentState; task: string }>>({});
  const [speaker, setSpeaker] = useState<{ from_agent: string; to_agent: string; text: string } | null>(null);
  const [walk, setWalk] = useState<Walk>(null);
  const [chat, setChat] = useState<Array<{ from: string; to: string; text: string; key: number }>>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<EventRow | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [names, setNames] = useState(DEFAULT_NAMES);
  const [namesError, setNamesError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState("");
  const [editInterval, setEditInterval] = useState("5");
  const [editBudget, setEditBudget] = useState("2");
  const cursor = useRef(0);
  const first = useRef(true);
  const queue = useRef<EventRow[]>([]);
  const refs = useRef<Record<string, HTMLDivElement | null>>({});
  const walkTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const busy = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/team/agents", { cache: "no-store", signal: controller.signal }).then(async (res) => {
      const data: unknown = await res.json();
      if (!res.ok || !Array.isArray(data)) throw new Error();
      setNames({ ...DEFAULT_NAMES, ...Object.fromEntries(data.filter((item) => isRec(item) && typeof item.id === "string" && typeof item.name === "string").map((item) => [item.id, item.name])) });
    }).catch(() => { if (!controller.signal.aborted) setNamesError("Could not load custom agent names; default names are shown."); });
    return () => controller.abort();
  }, []);

  const load = useCallback(async () => {
    if (busy.current) return;  // never let two polls process the same events
    busy.current = true;
    try {
    const s = await api(`sessions/${id}`);
    if (!s.ok || !isRec(s.data) || typeof s.data.status !== "string") {
      setError(isRec(s.data) && typeof s.data.detail === "string" ? s.data.detail : "Could not load this session.");
      return;
    }
    setError(null);
    setSession(s.data as unknown as Session);
    const ev = await api(`sessions/${id}/events?after=${cursor.current}`);
    if (!ev.ok || !Array.isArray(ev.data)) return;
    const rows = ev.data.filter((e): e is EventRow => isRec(e) && typeof e.id === "number" && e.id > cursor.current && typeof e.kind === "string" && typeof e.text === "string");
    if (rows.length === 0) return;
    cursor.current = rows[rows.length - 1].id;
    setEvents((prev) => [...prev, ...rows].slice(-600));
    setAgents((prev) => {
      const next = { ...prev };
      for (const e of rows) if (e.kind === "status" && e.agent) next[e.agent] = { state: (isRec(e.data) ? (e.data.state as AgentState) : "idle") ?? "idle", task: e.text };
      return next;
    });
    if (!first.current) {
      for (const e of rows) if (e.kind === "message") queue.current.push(e);
      const closed = rows.filter((e) => e.kind === "trade_closed");
      if (closed.length) setFlash(closed[closed.length - 1]);
      if (rows.some((e) => e.kind === "trade_closed" || e.kind === "trade_opened")) window.dispatchEvent(new Event("paper-updated"));
    } else {
      setChat(rows.filter((e) => e.kind === "message").slice(-30).map((e) => ({ from: e.agent ?? "", to: String(isRec(e.data) ? e.data.to : ""), text: e.text, key: e.id })));
    }
    first.current = false;
    const p = await api("proposals");
    if (p.ok && Array.isArray(p.data)) setProposals(p.data as Proposal[]);
    } finally {
      busy.current = false;
    }
  }, [id]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => { clearInterval(timer); clearInterval(tick); };
  }, [load]);

  // Speak and walk one message at a time so the conversation can be followed.
  useEffect(() => {
    const timer = setInterval(() => {
      const e = queue.current.shift();
      if (!e) { setSpeaker(null); setWalk(null); return; }
      const line = { from_agent: e.agent ?? "", to_agent: String(isRec(e.data) ? e.data.to : ""), text: e.text };
      setSpeaker(line);
      setChat((c) => [...c, { from: line.from_agent, to: line.to_agent, text: line.text, key: e.id }].slice(-60));
      const a = refs.current[line.from_agent], b = refs.current[line.to_agent];
      if (walkTimer.current) clearTimeout(walkTimer.current);
      if (a && b && a !== b) {
        const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
        const side = rb.left >= ra.left ? -1 : 1;
        setWalk({ id: line.from_agent, dx: rb.left + rb.width / 2 - (ra.left + ra.width / 2) + side * 52, dy: 6 });
        walkTimer.current = setTimeout(() => setWalk(null), 1500);
      } else setWalk(null);
    }, 1600);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { if (!flash) return; const t = setTimeout(() => setFlash(null), 12_000); return () => clearTimeout(t); }, [flash]);

  async function control(action: string) {
    const r = await api(`sessions/${id}/${action}`, "POST");
    if (!r.ok) setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "That did not work.");
    await load();
  }
  async function saveEdit() {
    const r = await api(`sessions/${id}/edit`, "POST", { name: editName, interval_minutes: Number(editInterval), max_ai_cost_usd: Number(editBudget) });
    if (!r.ok) { setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "Could not update the run."); return; }
    setEditing(false);
    await load();
  }
  async function remove() {
    if (!window.confirm("Delete this paper run? Its trades, notes and paper balance are removed for good.")) return;
    const r = await api(`sessions/${id}`, "DELETE");
    if (r.ok) { router.push("/runs"); return; }
    setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "Could not delete this run.");
  }
  async function decide(pid: string, verb: "approve" | "reject") {
    const r = await api(`proposals/${pid}/${verb}`, "POST");
    if (!r.ok) setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "Could not update the proposal.");
    await load();
  }

  if (!session) return <p className="research-panel surface-card">{error ?? "Loading session…"}</p>;
  const running = session.status === "running";
  const cycleBusy = running && Object.values(agents).some((a) => a.state === "working");
  const secs = session.next_cycle_at ? Math.round((new Date(session.next_cycle_at).getTime() - now) / 1000) : null;
  const countdown = !running ? "—" : cycleBusy ? "cycle running…" : secs === null || secs <= 0 ? "starting…" : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
  const results = events.filter((e) => e.kind === "trade_closed").reverse();
  const live = session.config.mode === "live_assist";
  const goalEv = [...events].reverse().find((e) => e.kind === "goal");
  const goalDone = events.some((e) => e.kind === "goal_reached");
  const tickets = events.filter((e) => e.kind === "ticket").reverse().slice(0, 6);
  const lessons = events.filter((e) => e.kind === "lesson").reverse();
  const u = session.usage;
  const cur = session.config.currency ?? (live ? session.config.margin_currency ?? "USDT" : "USDT");
  const sum = session.summary;
  const stateOf = (id2: string) => (running || session.status === "paused") && agents[id2]
    ? (session.status === "paused" && agents[id2].state === "working" ? { ...agents[id2], state: "idle" as AgentState } : agents[id2])
    : { state: "idle" as AgentState, task: "" };

  return (
    <>
      {namesError && <p className="research-error" role="alert">{namesError}</p>}
      {flash && isRec(flash.data) && (
        <div className={`session-flash ${(flash.data.net_pnl as number) >= 0 ? "win" : "loss"}`} role="status">
          <strong>{(flash.data.net_pnl as number) >= 0 ? "WIN" : "LOSS"}</strong> {flash.text}
        </div>
      )}
      <div className="run-header">
        <Link href="/runs" className="back-link"><ArrowLeft size={14} /> All runs</Link>
        <h1>{session.config.name || (live ? "Real-account run" : "Paper run")}</h1>
        <div className="run-tags">
          <span className={`tag ${live ? "tag-real" : "tag-paper"}`}>{live ? "Real account" : "Paper money"}</span>
          <span className="tag">{cur}</span>
          <span className="tag">{session.config.goal ? "Goal" : "Market-led · no target"}</span>
          {session.config.pinned?.length > 0 && <span className="tag">{session.config.restrict_to_pinned ? "Selected only" : "Pinned"}: {session.config.pinned.join(", ")}</span>}
          <span className="tag">Started {new Date(session.created_at).toLocaleString()}</span>
        </div>
      </div>
      <section className="surface-card" aria-label="Session status">
        <div className="card-heading">
          <div><span className="eyebrow">{live ? "AI TRADING SESSION · REAL ACCOUNT · YOU APPROVE EVERY ORDER" : "AI TRADING SESSION · PAPER MONEY, REAL PRICES"}</span>
            <h2>{running ? (live ? "The team is watching your real account" : "The team is trading") : session.status === "paused" ? "Paused" : "Session ended"}</h2></div>
          <div className="session-controls">
            {running && <button type="button" className="office-ghost" onClick={() => void control("run-now")}>Run a cycle now</button>}
            {running && <button type="button" className="office-ghost" onClick={() => void control("pause")}>Pause</button>}
            {session.status === "paused" && <button type="button" className="office-primary" onClick={() => void control("resume")}>Resume</button>}
            {session.status === "paused" && <button type="button" className="office-ghost" onClick={() => {
              setEditName(session.config.name ?? ""); setEditInterval(String(session.config.interval_minutes));
              setEditBudget(String(session.config.max_ai_cost_usd)); setEditing((current) => !current);
            }}>Edit run</button>}
            {session.status !== "stopped" && <button type="button" className="office-ghost" onClick={() => { if (window.confirm("Stop this session? Its cycles stop, and open paper positions will no longer be monitored by this run.")) void control("stop"); }}>Stop</button>}
            {!live && <button type="button" className="office-ghost danger" onClick={() => void remove()}>Delete run</button>}
          </div>
        </div>
        {error && <p className="research-error">{error}</p>}
        {session.note && <p className="research-limitation">{session.note}</p>}
        {editing && session.status === "paused" && <form className="office-controls" onSubmit={(event) => { event.preventDefault(); void saveEdit(); }}>
          <label>Run name<input value={editName} maxLength={80} onChange={(event) => setEditName(event.target.value)} /></label>
          <label>Cycle interval<select value={editInterval} onChange={(event) => setEditInterval(event.target.value)}>
            <option value="1">1 minute</option><option value="5">5 minutes</option><option value="10">10 minutes</option>
          </select></label>
          <label>AI dollar budget<input type="number" min="0.05" max="50" step="0.05" value={editBudget} onChange={(event) => setEditBudget(event.target.value)} /></label>
          <button className="office-primary" type="submit">Save changes</button>
        </form>}
        <div className="paper-kpis">
          <div><small>Status</small><strong>{session.status}</strong></div>
          {sum?.equity_in_currency != null && <div><small>Balance ({cur})</small><strong>{sum.equity_in_currency.toLocaleString(undefined, { maximumFractionDigits: 2 })}</strong></div>}
          {sum?.return_pct != null && <div><small>Return</small><strong className={sum.return_pct >= 0 ? "pos" : "neg"}>{sum.return_pct >= 0 ? "+" : ""}{sum.return_pct.toFixed(2)}%</strong></div>}
          <div><small>Every</small><strong>{session.config.interval_minutes} min</strong></div>
          <div><small>Next cycle</small><strong>{countdown}</strong></div>
          <div><small>Cycles done</small><strong>{session.cycles}</strong></div>
          <div><small>AI calls (skipped)</small><strong>{u.calls} ({u.skipped})</strong></div>
          <div><small>Reported AI cost vs budget</small><strong>${u.cost_usd.toFixed(3)} / ${session.config.max_ai_cost_usd}</strong></div>
        </div>
        {session.config.goal && (() => {
          const g = session.config.goal;
          const d = isRec(goalEv?.data) ? goalEv.data : null;
          const progress = d ? Math.max(0, Math.min(100, Number(d.progress_pct))) : 0;
          return (
            <div className={`goal-bar ${goalDone ? "done" : ""}`}>
              <div className="goal-bar-top"><b>Goal: {g.start_amount.toLocaleString()} → {g.target_amount.toLocaleString()} {cur}</b>
                <span>{goalDone ? "Target reached" : d ? `${Number(d.equity).toLocaleString(undefined, { maximumFractionDigits: 2 })} now · ${Number(d.hours_left).toFixed(1)} h left` : `deadline ${new Date(g.deadline).toLocaleString()}`}</span></div>
              <div className="goal-track"><i style={{ width: `${progress}%` }} /></div>
              <small>{progress.toFixed(0)}% of the gain needed. The goal never changes the risk limits, and the team will not take extra risk to catch up.</small>
            </div>
          );
        })()}
        <p className="options-foot">{live ? "Prices and your balance are real. The team only creates order tickets; nothing is sent until you approve it on the Trade desk." : "Prices, candles and news are real. Only the money is simulated."} The dollar budget covers reported costs only; Gemini charges are unknown and excluded. Gemini calls still count toward the run&apos;s call limit.
          A quiet market skips the AI call to save usage. If the AI is unavailable the team makes no trades.</p>
      </section>

      {tickets.length > 0 && (
        <section className="surface-card ai-waiting" aria-label="Orders waiting for your approval">
          <div className="card-heading"><div><span className="eyebrow">WAITING FOR YOU</span><h2>Orders the team proposed</h2></div>
            <a className="office-primary" href="/live" target="_blank" rel="noopener noreferrer" style={{ textDecoration: "none", display: "inline-grid", alignItems: "center" }}>Open the Trade desk</a></div>
          <p className="options-foot">Each proposal expires after a few minutes. Review the numbers on the Trade desk, then approve or decline.</p>
          <ul className="plan-notes">{tickets.map((e) => <li key={e.id}><b>{new Date(e.at).toLocaleTimeString()}</b> {e.text}</li>)}</ul>
        </section>
      )}

      <section className="surface-card office-card" aria-label="The trading team">
        <div className="office-layout">
          <div className="office-floor">
            {[ [TEAM[1]], [TEAM[0], TEAM[2]], [TEAM[3], TEAM[4]] ].map((group, row) => (
              <div className={`office-row ${row === 0 ? "office-row-boss" : ""}`} key={group[0].id} style={row === 0 ? undefined : { gridTemplateColumns: "repeat(2, minmax(0, 1fr))" }}>
              {group.map((a) => (
                <Desk key={a.id} a={{ ...a, name: names[a.id] ?? a.name }} st={stateOf(a.id)} names={names}
                  speaking={speaker?.from_agent === a.id && running} listening={speaker?.to_agent === a.id && running}
                  bubble={speaker} walk={walk} deskRef={(el) => { refs.current[a.id] = el; }} />
              ))}
              </div>
            ))}
          </div>
          <aside className="office-chat" aria-label="Team conversation" aria-live="polite">
            <h3>Team chat</h3>
            <div className="office-chat-list">
              {chat.length === 0 && <p className="office-chat-empty">Waiting for the first cycle…</p>}
              {chat.map((l) => (
                <div className="chat-line" key={l.key}>
                  <div className="chat-who"><b>{names[l.from] ?? l.from}</b><span>→ {names[l.to] ?? l.to}</span></div>
                  <p>{l.text}</p>
                </div>
              ))}
            </div>
          </aside>
        </div>
      </section>

      <section className="surface-card" aria-label="Trade results">
        <div className="card-heading"><div><span className="eyebrow">RESULT AFTER EACH SELL</span><h2>Closed trades</h2></div>
          <span className="quiet-badge">{results.length} this session</span></div>
        {results.length === 0 ? <p className="pie-empty">No trade has closed yet.</p> : (
          <div className="result-list">
            {results.map((e) => {
              const d = isRec(e.data) ? e.data : {};
              const pnl = Number(d.net_pnl ?? 0);
              return (
                <div key={e.id} className={`result-card ${pnl >= 0 ? "win" : "loss"}`}>
                  <div className="result-badge">{pnl >= 0 ? "WIN" : "LOSS"}</div>
                  <div>
                    <strong>{String(d.pair ?? "").replace("B-", "").replace("_USDT", "")} {String(d.side ?? "").toUpperCase()} · {String(d.leverage ?? 1)}x
                      · {String(d.strategy ?? "") || "no strategy named"}</strong>
                    <p>{e.text}</p>
                    <small>Entry {String(d.entry)} → exit {String(d.exit)} · closed by {String(d.closed_by)} · held {String(d.minutes_held)} min · costs {Number(d.fees_and_funding ?? 0).toFixed(3)} USDT · {new Date(e.at).toLocaleTimeString()}</small>
                  </div>
                  <div className="result-pnl">{usd(pnl)}<small>{usd(Number(d.return_pct_of_margin ?? 0), 1)}% of margin</small></div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="surface-card" aria-label="What the team learned">
        <div className="card-heading"><div><span className="eyebrow">LEARNING</span><h2>Lessons and proposed changes</h2></div>
          <a className="office-ghost" href="/agents" target="_blank" rel="noopener noreferrer" style={{ textDecoration: "none" }}>Agent files</a></div>
        <p className="options-foot">After closed trades the reviewer writes lessons into the agents&apos; .md files automatically. Anything that changes a setting waits for your approval.</p>
        {proposals.length > 0 && (
          <div className="proposal-list">
            {proposals.map((p) => (
              <div className="proposal" key={p.id}>
                <div><strong>{p.agent_id} · {p.param.replaceAll("_", " ")}: {p.old_value ?? "?"} → {p.new_value}</strong><p>{p.reason}</p></div>
                <div className="session-controls">
                  <button type="button" className="office-primary" onClick={() => void decide(p.id, "approve")}>Approve</button>
                  <button type="button" className="office-ghost" onClick={() => void decide(p.id, "reject")}>Reject</button>
                </div>
              </div>
            ))}
          </div>
        )}
        {lessons.length === 0 ? <p className="pie-empty">No lessons yet. They appear after the first closed trade.</p> : (
          <ul className="plan-notes">{lessons.map((e) => <li key={e.id}>{e.text}</li>)}</ul>
        )}
      </section>

      {!live && (sum?.own_paper_account
        ? <PaperTrading sessionId={id} currency={cur} fx={session.config.fx_inr_per_usdt ?? 1} />
        : <><p className="options-foot">This older run traded your shared practice account.</p><PaperTrading /></>)}

      <details className="surface-card office-evidence" aria-label="Full activity log">
        <summary>Full activity log ({events.filter((e) => e.kind !== "status").length} entries)</summary>
        <div className="cycle-groups">
          {groupCycles(events).map((group) => <section key={group.rows[0].id} className="cycle-group">
            <h3>{group.label}</h3>
            <div className="log-list">{[...group.rows].reverse().map((e) => (
            <div key={e.id} className={`log-row kind-${e.kind}`}><time>{new Date(e.at).toLocaleTimeString()}</time>
              <span className="log-kind">{e.kind.replace("_", " ")}</span><span>{e.agent ? `${names[e.agent] ?? e.agent}: ` : ""}{e.text}</span></div>
            ))}</div>
          </section>)}
        </div>
      </details>
    </>
  );
}
