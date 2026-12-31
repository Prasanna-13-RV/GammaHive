"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { RunCard, runCurrency, runProgress, useRuns, type Run } from "@/components/runs-list";

const GROUPS = [["on", "On track"], ["risk", "At risk"], ["off", "Off track"], ["idle", "Warming up"]] as const;

export function RunsBoard() {
  const { runs, error } = useRuns();
  const [now] = useState(() => Date.now());
  const active = (runs ?? []).filter((r) => r.status !== "stopped");
  const paper = active.filter((r) => r.config.mode === "paper");
  const paperUsdt = paper.reduce((s, r) => s + (r.summary?.equity_usdt ?? 0), 0);
  const paperStart = paper.reduce((s, r) => s + (r.summary?.starting_usdt ?? 0), 0);
  const tokens = (runs ?? []).reduce((s, r) => s + (r.usage?.input_tokens ?? 0) + (r.usage?.output_tokens ?? 0), 0);
  const cost = (runs ?? []).reduce((s, r) => s + (r.usage?.cost_usd ?? 0), 0);
  const ret = paperStart ? ((paperUsdt - paperStart) / paperStart) * 100 : null;
  const byTrack = (t: string) => active.filter((r: Run) => runProgress(r, now).track === t);

  return (
    <>
      <section className="kpi-strip big" aria-label="Your runs at a glance">
        <div><small>Active runs</small><strong>{runs ? active.length : "—"}</strong><em>{runs ? `${runs.length} in history` : ""}</em></div>
        <div><small>Paper balance (all runs)</small><strong>{runs ? `${paperUsdt.toLocaleString(undefined, { maximumFractionDigits: 0 })} USDT` : "—"}</strong>
          {ret !== null && <em className={`delta ${ret >= 0 ? "up" : "down"}`}>{ret >= 0 ? "+" : ""}{ret.toFixed(2)}%</em>}</div>
        <div><small>Real-account runs</small><strong>{runs ? active.filter((r) => r.config.mode === "live_assist").length : "—"}</strong><em>You approve every order</em></div>
        <div><small>AI tokens used</small><strong>{runs ? tokens.toLocaleString() : "—"}</strong><em>${cost.toFixed(2)} reported; Gemini excluded</em></div>
      </section>
      {error && <p className="research-error" role="alert">{error}</p>}
      {runs && active.length === 0 && (
        <div className="empty-state surface-card">
          <h3>No active runs</h3>
          <p>Start a paper (mock) run to practise, or a real-account run. Set a money goal, or leave it empty and let the team follow the market trend.</p>
          <Link href="/runs/new" className="office-primary"><Plus size={15} /> Start a run</Link>
        </div>
      )}
      <div className="track-columns">
        {GROUPS.map(([key, label]) => {
          const list = byTrack(key);
          if (!list.length) return null;
          return (
            <section key={key} className={`track-col tc-${key}`} aria-label={label}>
              <h3><span className={`track-pill tp-${key}`}>{label}</span><small>{list.length}</small></h3>
              {list.map((r) => <RunCard key={r.id} r={r} now={now} />)}
            </section>
          );
        })}
      </div>
      {runs && active.length > 0 && <p className="options-foot">Balances shown in each run&apos;s own currency ({[...new Set(active.map(runCurrency))].join(", ")}).</p>}
    </>
  );
}
