"use client";

import { ArrowUpRight, Pause, Play, Plus, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

export type Run = {
  id: string; status: "running" | "paused" | "stopped"; cycles: number; created_at: string; last_cycle_at: string | null; note: string | null;
  config: {
    name?: string; mode: "paper" | "live_assist"; currency?: "USDT" | "INR"; margin_currency?: "USDT" | "INR"; start_amount?: number | null;
    interval_minutes?: number; goal?: { start_amount: number; target_amount: number; deadline: string; rating?: string } | null;
  };
  usage: { cost_usd?: number; input_tokens?: number; output_tokens?: number; open_positions?: number } | null;
  summary?: { own_paper_account: boolean; starting_usdt: number | null; equity_usdt: number | null; return_pct: number | null; equity_in_currency: number | null };
};
type Track = "on" | "risk" | "off" | "idle";
type Filter = "all" | "active" | "paper" | "real" | "goal" | "market";
const TRACK_LABEL: Record<Track, string> = { on: "On track", risk: "At risk", off: "Off track", idle: "Not started" };
const FILTERS: Array<[Filter, string]> = [["all", "All"], ["active", "Active"], ["paper", "Paper"], ["real", "Real"], ["goal", "With goal"], ["market", "Market-led"]];

const money = (v: number, cur: string) => `${cur === "INR" ? "₹" : ""}${v.toLocaleString(undefined, { maximumFractionDigits: v < 100 ? 2 : 0 })}${cur === "INR" ? "" : " USDT"}`;
export const runCurrency = (r: Run) => r.config.currency ?? (r.config.mode === "live_assist" ? r.config.margin_currency ?? "USDT" : "USDT");
export const runName = (r: Run) => r.config.name || (r.config.goal ? `Goal ${r.config.goal.target_amount.toLocaleString()} ${runCurrency(r)}` : `${r.config.mode === "paper" ? "Paper" : "Real"} run`);

export function runProgress(r: Run, now: number): { track: Track; progress: number | null; ret: number | null } {
  const ret = r.summary?.return_pct ?? null;
  const goal = r.config.goal;
  const equity = r.summary?.equity_in_currency ?? null;
  if (goal && equity !== null) {
    const progress = Math.max(0, Math.min(1, (equity - goal.start_amount) / (goal.target_amount - goal.start_amount)));
    const created = Date.parse(r.created_at), deadline = Date.parse(goal.deadline);
    const elapsed = Math.max(0, Math.min(1, (now - created) / Math.max(1, deadline - created)));
    if (progress >= 1) return { track: "on", progress, ret };
    if (now >= deadline) return { track: "off", progress, ret };
    if (r.cycles === 0) return { track: "idle", progress, ret };
    // 5% tolerance so a freshly started run is not flagged before it has had time to trade.
    const track: Track = progress + 0.05 >= elapsed * 0.6 ? "on" : (ret ?? 0) >= -5 ? "risk" : "off";
    return { track, progress, ret };
  }
  if (r.cycles === 0 || ret === null) return { track: "idle", progress: null, ret };
  return { track: ret >= 0 ? "on" : ret >= -3 ? "risk" : "off", progress: null, ret };
}

export function useRuns(pollMs = 30000) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const res = await fetch("/api/team/sessions", { cache: "no-store" });
      const data: unknown = await res.json().catch(() => null);
      if (res.ok && Array.isArray(data)) { setRuns(data as Run[]); setError(null); }
      else setError((data as { detail?: string } | null)?.detail ?? "Your runs could not be loaded.");
    } catch { setError("The AI team service could not be reached."); }
  }, []);
  useEffect(() => {
    let active = true;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      if (!active || document.hidden || inFlight) return;
      inFlight = true;
      await load();
      inFlight = false;
      if (active && !document.hidden) timer = setTimeout(poll, pollMs);
    };
    const visibility = () => {
      if (timer) clearTimeout(timer);
      if (!document.hidden) void poll();
    };
    document.addEventListener("visibilitychange", visibility);
    void poll();
    return () => { active = false; if (timer) clearTimeout(timer); document.removeEventListener("visibilitychange", visibility); };
  }, [load, pollMs]);
  return { runs, error, reload: load };
}

export function RunCard({ r, now, onAction }: { r: Run; now: number; onAction?: (id: string, action: string) => void }) {
  const cur = runCurrency(r);
  const { track, progress, ret } = runProgress(r, now);
  const equity = r.summary?.equity_in_currency;
  const goal = r.config.goal;
  return (
    <article className={`run-card track-${track} ${r.status}`}>
      <header>
        <div className="run-tags">
          <span className={`tag ${r.config.mode === "paper" ? "tag-paper" : "tag-real"}`}>{r.config.mode === "paper" ? "Paper" : "Real"}</span>
          <span className="tag">{cur}</span>
          <span className="tag">{goal ? "Goal" : "Market-led"}</span>
        </div>
        <span className={`status-dot s-${r.status}`}>{r.status}</span>
      </header>
      <Link href={`/session/${r.id}`} className="run-title">{runName(r)} <ArrowUpRight size={14} /></Link>
      <div className="run-figures">
        <div><small>Balance</small><strong>{equity != null ? money(equity, cur) : "—"}</strong></div>
        <div><small>Return</small><strong className={ret == null ? "" : ret >= 0 ? "pos" : "neg"}>{ret == null ? "—" : `${ret >= 0 ? "+" : ""}${ret.toFixed(2)}%`}</strong></div>
        <div><small>Cycles</small><strong>{r.cycles}</strong></div>
      </div>
      {goal ? (
        <div className="run-progress">
          <div className="bar"><span style={{ width: `${Math.round((progress ?? 0) * 100)}%` }} /></div>
          <small>{Math.round((progress ?? 0) * 100)}% to {money(goal.target_amount, cur)} · by {new Date(goal.deadline).toLocaleDateString()}</small>
        </div>
      ) : <div className="run-progress"><small>Follows the market trend · no target</small></div>}
      <footer>
        <span className={`track-pill tp-${track}`}>{TRACK_LABEL[track]}</span>
        {onAction && (r.status !== "stopped" || r.config.mode === "paper") && (
          <div className="run-actions">
            {r.status !== "stopped" && (r.status === "running"
              ? <button type="button" aria-label="Pause run" title="Pause" onClick={() => onAction(r.id, "pause")}><Pause size={14} /></button>
              : <button type="button" aria-label="Resume run" title="Resume" onClick={() => onAction(r.id, "resume")}><Play size={14} /></button>)}
            {r.status !== "stopped" && <button type="button" aria-label="Stop run" title="Stop" onClick={() => onAction(r.id, "stop")}><Square size={14} /></button>}
            {r.config.mode === "paper" && <button type="button" className="danger" aria-label="Delete paper run" title="Delete paper run" onClick={() => onAction(r.id, "delete")}><Trash2 size={14} /></button>}
          </div>
        )}
      </footer>
    </article>
  );
}

export function RunsList() {
  const { runs, error, reload } = useRuns(10000);
  const [filter, setFilter] = useState<Filter>("all");
  const [now] = useState(() => Date.now());
  const [busy, setBusy] = useState<string | null>(null);

  async function act(id: string, action: string) {
    if (action === "stop" && !window.confirm("Stop this run? It cannot be restarted, but stays in your history.")) return;
    if (action === "delete" && !window.confirm("Delete this paper run? Its trades, notes and paper balance are removed for good.")) return;
    setBusy(id);
    const res = await fetch(action === "delete" ? `/api/team/sessions/${id}` : `/api/team/sessions/${id}/${action}`,
      { method: action === "delete" ? "DELETE" : "POST" }).catch(() => null);
    if (res && !res.ok) window.alert((await res.json().catch(() => null))?.detail ?? "That did not work. Try again.");
    await reload(); setBusy(null);
  }

  const shown = (runs ?? []).filter((r) => filter === "all" ? true : filter === "active" ? r.status !== "stopped"
    : filter === "paper" ? r.config.mode === "paper" : filter === "real" ? r.config.mode === "live_assist"
    : filter === "goal" ? !!r.config.goal : !r.config.goal);
  const count = (f: Filter) => (runs ?? []).filter((r) => f === "all" ? true : f === "active" ? r.status !== "stopped" : f === "paper" ? r.config.mode === "paper"
    : f === "real" ? r.config.mode === "live_assist" : f === "goal" ? !!r.config.goal : !r.config.goal).length;

  return (
    <section aria-label="Trading runs" aria-busy={busy !== null}>
      <div className="list-toolbar">
        <div className="pill-tabs" role="tablist" aria-label="Filter runs">
          {FILTERS.map(([f, label]) => (
            <button key={f} type="button" role="tab" aria-selected={filter === f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
              {label}<span>{count(f)}</span>
            </button>
          ))}
        </div>
        <Link href="/runs/new" className="office-primary"><Plus size={15} /> New run</Link>
      </div>
      {error && <p className="research-error" role="alert">{error}</p>}
      {runs === null && !error && <p className="muted-note">Loading your runs…</p>}
      {runs && shown.length === 0 && (
        <div className="empty-state surface-card">
          <h3>No runs here yet</h3>
          <p>Start a paper (mock) run to practise, or a real-account run where you approve every order.</p>
          <Link href="/runs/new" className="office-primary"><Plus size={15} /> Start a run</Link>
        </div>
      )}
      <div className="run-grid">{shown.map((r) => <RunCard key={r.id} r={r} now={now} onAction={(id, a) => void act(id, a)} />)}</div>
    </section>
  );
}
