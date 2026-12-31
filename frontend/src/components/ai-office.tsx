"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { PriceCharts, type ChartSeries } from "@/components/price-chart";
import { QuantCard, type Quant } from "@/components/quant-card";
import { EvidenceDetails, isRecord, type Message, type ResearchRun } from "@/components/research-panel";

/* ───────────────────────────── roster ───────────────────────────── */

type AgentId =
  | "orchestrator" | "news" | "technical" | "regime" | "strategy" | "quant"
  | "portfolio" | "verdict" | "options_desk" | "critic";
export type AgentState = "idle" | "working" | "done" | "error";

const AGENTS: Array<{ id: AgentId; name: string; role: string; shirt: string; hair: string; skin: string }> = [
  { id: "orchestrator", name: "Olivia", role: "Manager", shirt: "#71619d", hair: "#3b2f4d", skin: "#f1c9a5" },
  { id: "news", name: "Nora", role: "News desk", shirt: "#587b99", hair: "#8a5a3b", skin: "#f5d0b0" },
  { id: "technical", name: "Theo", role: "Chart analyst", shirt: "#4d8069", hair: "#1f1f26", skin: "#d9a67e" },
  { id: "regime", name: "Reggie", role: "Market regime", shirt: "#936447", hair: "#c9a24b", skin: "#f1c9a5" },
  { id: "strategy", name: "Stella", role: "Strategist", shirt: "#9a6072", hair: "#5a2b2b", skin: "#e8b995" },
  { id: "quant", name: "Quinn", role: "Strategy tester", shirt: "#c08a2e", hair: "#3d2a1c", skin: "#e8b995" },
  { id: "portfolio", name: "Penny", role: "Portfolio · CoinDCX", shirt: "#3f7f8f", hair: "#2a2a35", skin: "#c68d64" },
  { id: "verdict", name: "Vince", role: "Signal desk", shirt: "#b0604a", hair: "#222", skin: "#f5d0b0" },
  { id: "options_desk", name: "Otto", role: "Options desk", shirt: "#6b6fb0", hair: "#7a4a2a", skin: "#e8b995" },
  { id: "critic", name: "Cleo", role: "Critic", shirt: "#7a7a86", hair: "#d8d8e0", skin: "#f1c9a5" },
];
const NAME: Record<string, string> = {
  ...Object.fromEntries(AGENTS.map((a) => [a.id, a.name])),
  user: "You",
};
const IDLE: Record<AgentId, { state: AgentState; task: string }> = Object.fromEntries(
  AGENTS.map((a) => [a.id, { state: "idle" as AgentState, task: "" }]),
) as Record<AgentId, { state: AgentState; task: string }>;

/* ───────────────────────────── types ───────────────────────────── */

type Line = { from_agent: string; to_agent: string; text: string; timestamp: string };
type Component = { name: string; signal: number; weight: number; contribution: number; note: string };
type Plan = {
  venue: "spot" | "futures" | "options"; side: string; fit: "best" | "ok" | "avoid"; title: string; summary: string;
  how_it_profits: string; size: string; entry: number | null; stop: number | null; target: number | null;
  profit_at_target: number | null; loss_at_stop: number | null; leverage: number | null; liquidation: number | null;
  notes: string[];
};
type Verdict = {
  plans?: Plan[];
  action: string; label: string; score: number; confidence: number; headline: string; timing: string;
  reasons_for: string[]; reasons_against: string[]; components: Component[];
  price: number | null; entry_low: number | null; entry_high: number | null;
  stop: number | null; target: number | null; risk_reward: number | null; caveats: string[];
};
type Idea = {
  option_type: "call" | "put"; days_to_expiry: number; strike: number; moneyness: string;
  premium_per_unit: number; units: number; cost: number; breakeven: number; breakeven_move_pct: number;
  prob_profit: number; scenario_price: number; scenario_payoff: number; scenario_roi_pct: number;
  delta: number; theta_per_day: number; recommended: boolean; expiry: string;
};
type Desk = {
  status: "ready" | "no_trade"; summary: string; underlying: string; quote_currency: string; spot: number;
  budget: number; volatility_used: number; direction: "call" | "put" | null; ideas: Idea[]; caveats: string[];
};

/* ───────────────────────────── helpers ───────────────────────────── */

const num = (v: number | null | undefined, max = 2) =>
  typeof v === "number" && Number.isFinite(v)
    ? new Intl.NumberFormat(undefined, {
        maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 1 ? max : Math.abs(v) >= 0.01 ? 4 : 8,
      }).format(v)
    : "—";
const POPULAR = ["BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "ADA", "AVAX", "LINK", "LTC"];

function isLine(v: unknown): v is Line {
  return isRecord(v) && typeof v.from_agent === "string" && typeof v.to_agent === "string" && typeof v.text === "string";
}
function isRun(v: unknown): v is ResearchRun {
  return isRecord(v) && typeof v.conversation_id === "string" && Array.isArray(v.messages) &&
    typeof v.instrument === "string" && typeof v.timestamp === "string" && isRecord(v.errors) &&
    Array.isArray(v.limitations);
}
function findPayload<T>(run: ResearchRun | null, agent: string): T | null {
  const m = run?.messages.find((x: Message) => x.sender_agent === agent);
  return m ? (m.payload as unknown as T) : null;
}
function tone(action: string): "buy" | "sell" | "wait" {
  return action.includes("buy") ? "buy" : action.includes("sell") ? "sell" : "wait";
}

/* ───────────────────────────── office ───────────────────────────── */

export type AgentLook = { id: string; name: string; role: string; shirt: string; hair: string; skin: string };

export function Person({ a }: { a: AgentLook }) {
  return (
    <svg className="office-person" viewBox="0 0 64 64" aria-hidden="true">
      <g className="op-body">
        <rect x="16" y="32" width="32" height="30" rx="12" fill={a.shirt} />
        <rect className="op-arm op-arm-l" x="11" y="36" width="9" height="20" rx="4.5" fill={a.shirt} />
        <rect className="op-arm op-arm-r" x="44" y="36" width="9" height="20" rx="4.5" fill={a.shirt} />
        <rect x="28" y="26" width="8" height="9" rx="3" fill={a.skin} />
        <circle className="op-head" cx="32" cy="19" r="10.5" fill={a.skin} />
        <path d="M21.5 18c0-8 5-11.5 10.5-11.5S42.5 10 42.5 18c-3-3.5-6-4.5-10.5-4.5S24.5 14.5 21.5 18z" fill={a.hair} />
        <circle cx="28" cy="20" r="1.2" fill="#2a2630" />
        <circle cx="36" cy="20" r="1.2" fill="#2a2630" />
        <path className="op-mouth" d="M29 24.5q3 2 6 0" stroke="#2a2630" strokeWidth="1.2" fill="none" strokeLinecap="round" />
      </g>
    </svg>
  );
}

export type Walk = { id: string; dx: number; dy: number } | null;

export function Desk({
  a, st, speaking, listening, bubble, walk, deskRef, names,
}: {
  a: AgentLook; st: { state: AgentState; task: string };
  speaking: boolean; listening: boolean; bubble: { to_agent: string; text: string } | null; walk: Walk; names?: Record<string, string>;
  deskRef: (el: HTMLDivElement | null) => void;
}) {
  const walking = walk !== null && walk.id === a.id;
  return (
    <div ref={deskRef} className={`office-desk is-${st.state}${speaking ? " is-speaking" : ""}${listening ? " is-listening" : ""}${walking ? " is-walking" : ""}${a.id === "orchestrator" ? " is-boss" : ""}`}>
      <div className="office-actor" style={walking ? { transform: `translate(${walk.dx}px, ${walk.dy}px)` } : undefined}>
        {bubble && speaking && (
          <div className="office-bubble" role="status">
            <span className="office-bubble-to">to {(names ?? NAME)[bubble.to_agent] ?? bubble.to_agent}</span>
            {bubble.text}
          </div>
        )}
        <Person a={a} />
      </div>
      <div className="office-table">
        <div className="office-monitor"><i /><i /><i /><i /></div>
        <div className="office-keys" />
      </div>
      <div className="office-plate">
        <strong>{a.name}</strong>
        <small>{a.role}</small>
      </div>
      <div className={`office-badge badge-${st.state}`}>
        {st.state === "working" ? st.task || "Working…" : st.state === "done" ? (st.task || "Done") :
          st.state === "error" ? (st.task || "Problem") : "Idle"}
      </div>
    </div>
  );
}

/* ───────────────────────────── cards ───────────────────────────── */


type Slice = { label: string; value: number; color: string; note?: string };

function Pie({ slices, center, label }: { slices: Slice[]; center: string; label: string }) {
  const total = slices.reduce((t, x) => t + x.value, 0);
  if (total <= 0) return <p className="pie-empty">Nothing to chart yet.</p>;
  let offset = 25; // start at 12 o'clock
  return (
    <div className="pie">
      <svg viewBox="0 0 42 42" role="img" aria-label={label}>
        <circle cx="21" cy="21" r="15.9155" fill="none" stroke="var(--border)" strokeWidth="6" />
        {slices.map((x) => {
          const pct = (x.value / total) * 100;
          const el = (
            <circle key={x.label} cx="21" cy="21" r="15.9155" fill="none" stroke={x.color} strokeWidth="6"
              strokeDasharray={`${Math.max(pct - 0.6, 0)} ${100 - Math.max(pct - 0.6, 0)}`} strokeDashoffset={offset} />
          );
          offset -= pct;
          return el;
        })}
        <text x="21" y="22.5" textAnchor="middle" className="pie-center">{center}</text>
      </svg>
      <ul className="pie-legend">
        {slices.map((x) => (
          <li key={x.label}><i style={{ background: x.color }} /><span>{x.label}{x.note ? <small> {x.note}</small> : null}</span>
            <b>{((x.value / total) * 100).toFixed(0)}%</b></li>
        ))}
      </ul>
    </div>
  );
}

const GREENS = ["#2f8f68", "#4fae84", "#76c79f", "#9fdbbb", "#c3ead6"];
const REDS = ["#b9475f", "#d06a7e", "#df8d9c", "#ebb0ba", "#f4d0d6"];
const CATS = ["#6f5fb0", "#3f8fb5", "#d19a3f", "#4fae84", "#c2587a", "#8a8f99"];

function SignalPie({ comps }: { comps: Component[] }) {
  const pos = comps.filter((c) => c.contribution > 0.05).sort((a, b) => b.contribution - a.contribution);
  const neg = comps.filter((c) => c.contribution < -0.05).sort((a, b) => a.contribution - b.contribution);
  const bull = pos.reduce((t, c) => t + c.contribution, 0);
  const bear = -neg.reduce((t, c) => t + c.contribution, 0);
  const slices: Slice[] = [
    ...pos.map((c, i) => ({ label: c.name, value: c.contribution, color: GREENS[Math.min(i, 4)], note: "bullish" })),
    ...neg.map((c, i) => ({ label: c.name, value: -c.contribution, color: REDS[Math.min(i, 4)], note: "bearish" })),
  ];
  return (
    <div className="pie-block">
      <h3>What is pushing the call</h3>
      <p className="pie-sub">Rule-based indicator contributions, not AI probabilities: bullish pull {bull.toFixed(0)} vs bearish pull {bear.toFixed(0)}.</p>
      <Pie slices={slices} center={bull >= bear ? "Bullish" : "Bearish"} label="Share of bullish and bearish signals" />
    </div>
  );
}

const FIT = { best: "Best fit", ok: "Possible", avoid: "Not suited" } as const;
const VENUE = { spot: "Coin (spot)", futures: "Futures", options: "Options" } as const;

function PaperButton({ plan, pair, budget }: { plan: Plan; pair: string; budget: number }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const side = plan.side === "Short" ? "short" : plan.side === "Long" || plan.side === "Buy" ? "long" : null;
  if (!side || (plan.venue !== "spot" && plan.venue !== "futures")) return null;
  async function go() {
    setBusy(true); setMsg(null);
    try {
      const res = await fetch("/api/paper", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "open", pair, venue: plan.venue, side, margin: budget, leverage: plan.leverage ?? 1,
          stop: plan.stop, target: plan.target, source: "verdict" }),
      });
      const json: unknown = await res.json().catch(() => ({}));
      if (res.ok) { setMsg("Opened in your paper account."); window.dispatchEvent(new Event("paper-updated")); }
      else setMsg(isRecord(json) && typeof json.detail === "string" ? json.detail : "Could not open the paper trade.");
    } catch { setMsg("Could not reach the paper account."); } finally { setBusy(false); }
  }
  return (
    <div className="plan-paper">
      <button type="button" className="office-ghost" disabled={busy} onClick={() => void go()}>{busy ? "Opening…" : "Paper-trade this"}</button>
      {msg && <small>{msg}{msg === "Opened in your paper account." && <> <Link href="/paper">View practice account</Link> (separate from trading runs).</>}</small>}
    </div>
  );
}

function PlanCards({ plans, quote, pair, budget }: { plans: Plan[]; quote: string; pair: string; budget: number }) {
  if (plans.length === 0) return <p className="plan-none">No trade is recommended right now. Waiting is the plan.</p>;
  return (
    <div className="plan-grid">
      {plans.map((p) => (
        <section key={p.venue} className={`plan-card fit-${p.fit}`}>
          <div className="plan-head"><span className="plan-venue">{VENUE[p.venue]}</span><span className="plan-fit">{FIT[p.fit]}</span></div>
          <h4><span className="plan-side">{p.side}</span> {p.title}</h4>
          <p>{p.summary}</p>
          <p className="plan-profit"><b>How you profit:</b> {p.how_it_profits}</p>
          {p.profit_at_target !== null && (
            <div className="plan-nums">
              <div><small>If it goes our way</small><strong className="pos">{p.profit_at_target >= 0 ? "+" : ""}{num(p.profit_at_target, 2)} {quote}</strong></div>
              <div><small>{p.venue === "options" ? "Worst case" : "If stop hits"}</small><strong className="neg">−{num(Math.abs(p.loss_at_stop ?? 0), 2)} {quote}</strong></div>
              {p.liquidation !== null && <div><small>Liquidation ≈</small><strong>{num(p.liquidation, 0)}</strong></div>}
            </div>
          )}
          <p className="plan-size"><small>Size</small> {p.size}</p>
          {p.notes.length > 0 && <ul className="plan-notes">{p.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          {p.fit !== "avoid" && <PaperButton plan={p} pair={pair} budget={budget} />}
        </section>
      ))}
    </div>
  );
}

function VerdictCard({ v, instrument, budget }: { v: Verdict; instrument: string; budget: number }) {
  const t = tone(v.action);
  const pct = Math.max(0, Math.min(100, (v.score + 100) / 2));
  return (
    <article className={`surface-card verdict-card verdict-${t}`} aria-label="Agent verdict">
      <div className="verdict-top">
        <div>
          <span className="eyebrow">THE TEAM&apos;S CALL · {instrument.replace("B-", "").replace("_", "/")}</span>
          <div className="verdict-label">{v.label}</div>
          <p className="verdict-headline">{v.headline}</p>
          <p className="verdict-timing">{v.timing}</p>
        </div>
        <div className="verdict-meter" aria-label={`Score ${v.score} out of 100`}>
          <div className="verdict-meter-bar"><span style={{ left: `${pct}%` }} /></div>
          <div className="verdict-meter-scale"><span>Sell</span><span>Wait</span><span>Buy</span></div>
          <div className="verdict-stats">
            <div><small>Score</small><strong>{v.score > 0 ? "+" : ""}{v.score.toFixed(0)}</strong></div>
            <div><small>Confidence</small><strong>{Math.round(v.confidence * 100)}%</strong></div>
          </div>
        </div>
      </div>
      {v.stop !== null && v.target !== null && (
        <div className="verdict-levels">
          <div><small>Price now</small><strong>{num(v.price)}</strong></div>
          <div><small>{t === "sell" ? "Sell zone" : "Entry zone"}</small><strong>{num(v.entry_low)} – {num(v.entry_high)}</strong></div>
          <div><small>Stop-loss</small><strong>{num(v.stop)}</strong></div>
          <div><small>Target</small><strong>{num(v.target)}</strong></div>
          <div><small>Reward : risk</small><strong>{v.risk_reward ? `${v.risk_reward}:1` : "—"}</strong></div>
        </div>
      )}
      <h3 className="plan-title">How to act on it</h3>
      <PlanCards plans={v.plans ?? []} quote={instrument.split("_")[1] ?? "USDT"} pair={instrument} budget={budget} />
      <div className="pie-row"><SignalPie comps={v.components} /></div>
      <div className="verdict-reasons">
        <div><h3>For</h3>{v.reasons_for.length ? <ul>{v.reasons_for.map((r) => <li key={r}>{r}</li>)}</ul> : <p>Nothing strongly bullish.</p>}</div>
        <div><h3>Against</h3>{v.reasons_against.length ? <ul>{v.reasons_against.map((r) => <li key={r}>{r}</li>)}</ul> : <p>Nothing strongly bearish.</p>}</div>
      </div>
      <details className="verdict-details">
        <summary>How the score was built</summary>
        <div className="component-list">
          {v.components.map((c) => (
            <div className="component-row" key={c.name}>
              <span>{c.name}</span>
              <div className="component-bar"><i className={c.contribution >= 0 ? "pos" : "neg"}
                style={{ width: `${Math.min(100, Math.abs(c.signal) * 100)}%` }} /></div>
              <span className="component-note">{c.note}</span>
            </div>
          ))}
        </div>
      </details>
      <p className="verdict-caveat">{v.caveats.join(" ")}</p>
    </article>
  );
}

function OptionsCard({ d }: { d: Desk }) {
  return (
    <article className="surface-card options-card" aria-label="Options desk">
      <div className="card-heading">
        <div><span className="eyebrow">OPTIONS DESK · BUDGET {num(d.budget, 0)} {d.quote_currency}</span>
          <h2>{d.status === "ready" ? `Long ${d.direction} ideas for ${d.underlying}` : "No option trade right now"}</h2></div>
        <span className="quiet-badge">Model-priced</span>
      </div>
      <p className="options-summary">{d.summary}</p>
      {d.status === "ready" && (
        <div className="options-table-wrap">
          <table className="options-table">
            <thead><tr>
              <th>Expiry</th><th>Strike</th><th>Premium / {d.underlying}</th><th>You get</th>
              <th>Breakeven</th><th>Chance of profit*</th><th>If it moves our way**</th>
            </tr></thead>
            <tbody>
              {d.ideas.map((i) => (
                <tr key={`${i.days_to_expiry}-${i.strike}`} className={i.recommended ? "is-best" : ""}>
                  <td>{i.days_to_expiry} days{i.recommended && <span className="best-pill">Best fit</span>}</td>
                  <td>{num(i.strike, 0)}<small>{i.moneyness}</small></td>
                  <td>{num(i.premium_per_unit)}</td>
                  <td>{i.units.toFixed(4)} {d.underlying}<small>max loss {num(i.cost, 0)}</small></td>
                  <td>{num(i.breakeven, 0)}<small>{i.breakeven_move_pct > 0 ? "+" : ""}{i.breakeven_move_pct.toFixed(1)}%</small></td>
                  <td>{Math.round(i.prob_profit * 100)}%</td>
                  <td className={i.scenario_roi_pct < 0 ? "neg" : "pos"}>
                    {i.scenario_roi_pct > 0 ? "+" : ""}{i.scenario_roi_pct.toFixed(0)}%
                    <small>price reaches {num(i.scenario_price, 0)} · {i.scenario_payoff >= 0 ? "+" : ""}{num(i.scenario_payoff, 0)} {d.quote_currency}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="options-foot">
        * Model estimate. ** A typical (one standard deviation) move in the verdict&apos;s direction by that expiry.
        Volatility used: {(d.volatility_used * 100).toFixed(0)}% a year. {d.caveats.slice(0, 1)}
      </p>
    </article>
  );
}

type Holding = { currency: string; wallet: string; total: string; value_usdt: string | null };
type Account = {
  status: "connected" | "not_configured" | "error"; message: string | null; holdings: Holding[];
  total_value_usdt: string | null; unpriced_currencies: string[]; futures_error: string | null;
};

function HoldingsPie({ holdings }: { holdings: Holding[] }) {
  const byAsset = new Map<string, number>();
  for (const h of holdings) {
    const v = Number(h.value_usdt);
    if (Number.isFinite(v) && v > 0) byAsset.set(h.currency, (byAsset.get(h.currency) ?? 0) + v);
  }
  const sorted = [...byAsset.entries()].sort((a, b) => b[1] - a[1]);
  const top = sorted.slice(0, 5);
  const rest = sorted.slice(5).reduce((t, [, v]) => t + v, 0);
  const slices: Slice[] = top.map(([label, value], i) => ({ label, value, color: CATS[i] }));
  if (rest > 0) slices.push({ label: "Other", value: rest, color: CATS[5] });
  if (slices.length === 0) return null;
  return (
    <div className="pie-block">
      <h3>Where your money is</h3>
      <Pie slices={slices} center="Mix" label="Portfolio allocation by value" />
    </div>
  );
}

type Trade = { venue: string; pair: string; side: string | null; price: number; quantity: number; fee: number | null; time: number | null };
type Position = { pair: string; margin_currency: string; size: number; avg_price: number; liquidation_price: number | null; locked_margin: number | null; leverage: number | null };
type History = { status: string; message: string | null; spot_trades: Trade[]; futures_trades: Trade[]; futures_positions: Position[]; errors: Record<string, string> };

function AccountHistory() {
  const [h, setH] = useState<History | null>(null);
  const [loading, setLoading] = useState(false);
  async function load() {
    setLoading(true);
    try {
      const res = await fetch("/api/coindcx-account/history?pair=B-BTC_USDT", { cache: "no-store" });
      const data: unknown = await res.json();
      if (res.ok && isRecord(data)) setH(data as unknown as History);
      else setH({ status: "error", message: isRecord(data) && typeof data.error === "string" ? data.error : "History is unavailable.", spot_trades: [], futures_trades: [], futures_positions: [], errors: {} });
    } catch { setH({ status: "error", message: "History could not be reached.", spot_trades: [], futures_trades: [], futures_positions: [], errors: {} }); }
    finally { setLoading(false); }
  }
  const when = (t: number | null) => (t ? new Date(t).toLocaleString() : "—");
  return (
    <div className="account-history">
      <button type="button" className="office-ghost" onClick={() => void load()} disabled={loading}>{loading ? "Loading…" : "Load trade history & futures positions"}</button>
      {h?.message && <p className="research-error">{h.message}</p>}
      {h && h.status === "connected" && (
        <>
          <h3 className="plan-title">Open futures positions (INR and USDT margin kept separate)</h3>
          {h.futures_positions.length === 0 ? <p className="pie-empty">No open futures positions.</p> : (
            <table className="options-table"><thead><tr><th>Pair</th><th>Margin</th><th>Size</th><th>Avg price</th><th>Liquidation</th></tr></thead>
              <tbody>{h.futures_positions.map((p) => <tr key={p.pair + p.margin_currency}><td>{p.pair}</td><td>{p.margin_currency}</td>
                <td>{p.size > 0 ? "Long" : "Short"} {Math.abs(p.size)}</td><td>{p.avg_price}</td><td>{p.liquidation_price ?? "—"}</td></tr>)}</tbody></table>
          )}
          <h3 className="plan-title">Recent spot trades</h3>
          {h.spot_trades.length === 0 ? <p className="pie-empty">None returned.</p> : (
            <table className="options-table"><thead><tr><th>When</th><th>Pair</th><th>Side</th><th>Price</th><th>Qty</th><th>Fee</th></tr></thead>
              <tbody>{h.spot_trades.map((t, i) => <tr key={i}><td>{when(t.time)}</td><td>{t.pair}</td><td>{t.side}</td><td>{t.price}</td><td>{t.quantity}</td><td>{t.fee ?? "—"}</td></tr>)}</tbody></table>
          )}
          <h3 className="plan-title">Recent BTC futures trades (30 days)</h3>
          {h.futures_trades.length === 0 ? <p className="pie-empty">None returned.</p> : (
            <table className="options-table"><thead><tr><th>When</th><th>Side</th><th>Price</th><th>Qty</th><th>Fee</th></tr></thead>
              <tbody>{h.futures_trades.map((t, i) => <tr key={i}><td>{when(t.time)}</td><td>{t.side}</td><td>{t.price}</td><td>{t.quantity}</td><td>{t.fee ?? "—"}</td></tr>)}</tbody></table>
          )}
          {Object.entries(h.errors).map(([k, v]) => <p className="research-limitation" key={k}>{k.replaceAll("_", " ")}: {v}</p>)}
        </>
      )}
    </div>
  );
}

export function CoinDCXAccount() {
  const [acct, setAcct] = useState<Account | null>(null);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/coindcx-account", { cache: "no-store" });
      const data: unknown = await res.json();
      if (res.ok && isRecord(data) && typeof data.status === "string") setAcct(data as unknown as Account);
      else setAcct({ status: "error", message: isRecord(data) && typeof data.error === "string" ? data.error : "CoinDCX account is unavailable.",
        holdings: [], total_value_usdt: null, unpriced_currencies: [], futures_error: null });
    } catch {
      setAcct({ status: "error", message: "CoinDCX account could not be reached.", holdings: [], total_value_usdt: null, unpriced_currencies: [], futures_error: null });
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  return (
    <article className="surface-card account-card" aria-label="CoinDCX account">
      <div className="card-heading">
        <div><span className="eyebrow">COINDCX CONNECTION</span><h2>Your portfolio</h2></div>
        <button type="button" className="office-ghost" onClick={() => void load()} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>
      {!acct && <p>Connecting to CoinDCX…</p>}
      {acct?.status === "not_configured" && (
        <div className="account-note">
          <strong>Not connected yet.</strong>
          <p>Create a read-only API key at CoinDCX, then save it in <Link href="/settings">Settings</Link>.</p>
          <p>Real trading requires separate explicit approval. Never allow withdrawals on your API key.</p>
        </div>
      )}
      {acct?.status === "error" && <p className="research-error">{acct.message}</p>}
      {acct?.status === "connected" && (
        <>
          <div className="account-total"><small>Total value</small><strong>${acct.total_value_usdt}</strong><span className="live-dot">Connected</span></div>
          <HoldingsPie holdings={acct.holdings} />
          {acct.holdings.length === 0 ? <p>No balances in this account.</p> : (
            <table className="options-table">
              <thead><tr><th>Asset</th><th>Wallet</th><th>Amount</th><th>Value (USDT)</th></tr></thead>
              <tbody>{acct.holdings.map((h) => (
                <tr key={`${h.wallet}-${h.currency}`}><td>{h.currency}</td><td>{h.wallet === "futures" ? `Futures · ${h.currency === "INR" ? "INR margin" : h.currency + " margin"}` : "Spot"}</td>
                  <td>{Number(h.total).toLocaleString(undefined, { maximumFractionDigits: 6 })}</td>
                  <td>{h.value_usdt ? Number(h.value_usdt).toLocaleString() : "no price"}</td></tr>
              ))}</tbody>
            </table>
          )}
          {acct.futures_error && <p className="research-limitation">Futures wallet: {acct.futures_error}</p>}
          <AccountHistory />
        </>
      )}
    </article>
  );
}

/* ───────────────────────────── main ───────────────────────────── */

export function AIOffice({ initialCoin = "BTC" }: { initialCoin?: string }) {
  const [coin, setCoin] = useState(initialCoin);
  const [coins, setCoins] = useState<string[]>(["BTC", "ETH"]);
  const pair = `B-${coin.trim().toUpperCase()}_USDT`;
  const coinOk = coins.includes(coin.trim().toUpperCase());
  const [budget, setBudget] = useState("100");
  const [budgetCur, setBudgetCur] = useState<"USDT" | "INR">("USDT");
  const [fxNote, setFxNote] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [agents, setAgents] = useState(IDLE);
  const [lines, setLines] = useState<Line[]>([]);
  const [speaker, setSpeaker] = useState<Line | null>(null);
  const [run, setRun] = useState<ResearchRun | null>(null);
  const [history, setHistory] = useState<ResearchRun[] | null>(null);
  const [aiReview, setAiReview] = useState<{ coin: string; provider: string; model: string; as_of: string; review: { action: string; summary: string; timing: string; risks: string[] } } | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const queue = useRef<Line[]>([]);
  const chatEnd = useRef<HTMLDivElement>(null);
  const deskRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const walkTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [walk, setWalk] = useState<Walk>(null);
  const [auto, setAuto] = useState("0");
  const startRef = useRef<() => Promise<void>>(async () => {});
  const runningRef = useRef(false);

  async function reviewWithAI() {
    const asset = coin.trim().toUpperCase();
    if (!/^[A-Z0-9]{2,12}$/.test(asset)) { setAiError("Enter a valid coin."); return; }
    setAiBusy(true); setAiError(null); setAiReview(null);
    try {
      const res = await fetch("/api/team/market-review", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ coin: asset }),
      });
      const data: unknown = await res.json();
      if (!res.ok || !isRecord(data) || !isRecord(data.review) ||
        typeof data.provider !== "string" || typeof data.model !== "string" || typeof data.as_of !== "string" ||
        typeof data.review.action !== "string" || typeof data.review.summary !== "string" ||
        typeof data.review.timing !== "string" || !Array.isArray(data.review.risks) ||
        !data.review.risks.every((risk: unknown) => typeof risk === "string")) {
        setAiError(isRecord(data) && typeof data.detail === "string" ? data.detail : "AI review was unavailable.");
        return;
      }
      setAiReview({ coin: asset, provider: data.provider, model: data.model, as_of: data.as_of,
        review: { action: data.review.action, summary: data.review.summary, timing: data.review.timing, risks: data.review.risks } });
    } catch { setAiError("AI review service could not be reached."); } finally { setAiBusy(false); }
  }

  // The speaker walks over to whoever they are talking to, then returns to their desk.
  const startWalk = useCallback((line: Line) => {
    const from = deskRefs.current[line.from_agent], to = deskRefs.current[line.to_agent];
    if (walkTimer.current) clearTimeout(walkTimer.current);
    if (!from || !to || from === to) { setWalk(null); return; }
    const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
    const side = b.left + b.width / 2 >= a.left + a.width / 2 ? -1 : 1;  // stand beside the listener, facing them
    setWalk({ id: line.from_agent, dx: b.left + b.width / 2 - (a.left + a.width / 2) + side * 52, dy: b.top - a.top + 6 });
    walkTimer.current = setTimeout(() => setWalk(null), 1500);
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/futures-coins", { cache: "no-store" });
        const data: unknown = await res.json();
        if (res.ok && isRecord(data) && Array.isArray(data.coins) && data.coins.length > 0) {
          const all = data.coins.filter((c: unknown): c is string => typeof c === "string");
          setCoins([...POPULAR.filter((c) => all.includes(c)), ...all.filter((c) => !POPULAR.includes(c))]);
        }
      } catch { /* keep the BTC/ETH fallback */ }
    })();
  }, []);

  // Show chat lines one at a time so the conversation is readable.
  useEffect(() => {
    const timer = setInterval(() => {
      const next = queue.current.shift();
      if (next) {
        setLines((prev) => [...prev, next]);
        setSpeaker(next);
        startWalk(next);
      } else if (!running) {
        setSpeaker(null);
        setWalk(null);
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [running, startWalk]);
  useEffect(() => { chatEnd.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [lines]);

  function applyEvent(event: unknown) {
    if (!isRecord(event)) return;
    if (event.type === "fx" && typeof event.amount === "number" && typeof event.budget_usdt === "number" && typeof event.inr_per_usdt === "number") {
      setFxNote(`₹${event.amount.toLocaleString("en-IN")} ≈ ${event.budget_usdt.toLocaleString()} USDT at ₹${event.inr_per_usdt.toFixed(2)} per USDT. CoinDCX futures are priced in USDT, so the team's plans below are in USDT.`);
      return;
    }
    if (event.type === "status" && typeof event.agent === "string" && event.agent in IDLE) {
      const state = event.state === "working" || event.state === "done" || event.state === "error" ? event.state : "idle";
      setAgents((prev) => ({ ...prev, [event.agent as AgentId]: { state, task: typeof event.task === "string" ? event.task : "" } }));
    } else if (event.type === "message" && isLine(event)) {
      queue.current.push(event);
    } else if (event.type === "result" && isRun(event.run)) {
      setRun(event.run);
    } else if (event.type === "error") {
      const d = event.detail;
      setError(typeof d === "string" ? d : isRecord(d) ? Object.entries(d).map(([k, v]) => `${k}: ${String(v)}`).join("; ") : "Research failed.");
    }
  }

  async function startResearch(withAI = false) {
    if (runningRef.current) return;
    const amount = Number(budget);
    if (!coinOk) {
      setError(`"${coin}" is not an active CoinDCX futures coin. Pick one from the list.`);
      return;
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      setError("Enter the amount you want to invest (greater than zero).");
      return;
    }
    runningRef.current = true;
    setRunning(true); setError(null); setRun(null); setHistory(null); setFxNote(null);
    setAgents(IDLE); setLines([]); setSpeaker(null); queue.current = [];
    try {
      const res = await fetch("/api/research-stream", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pair, budget: amount, budget_currency: budgetCur }),
      });
      if (!res.ok || !res.body) {
        const data: unknown = await res.json().catch(() => ({}));
        const d = isRecord(data) ? (data.detail ?? data.error) : null;
        setError(typeof d === "string" ? d : isRecord(d) ? Object.entries(d).map(([k, v]) => `${k}: ${String(v)}`).join("; ") : "Research could not be started.");
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let completed = false;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let nl: number;
        while ((nl = buffer.indexOf("\n")) >= 0) {
          const text = buffer.slice(0, nl).trim();
          buffer = buffer.slice(nl + 1);
          if (!text) continue;
          try {
            const event: unknown = JSON.parse(text);
            applyEvent(event);
            if (isRecord(event) && event.type === "result" && isRun(event.run)) completed = true;
          } catch { /* ignore a malformed line */ }
        }
      }
      if (withAI && completed) await reviewWithAI();
    } catch {
      setError("The research service could not be reached.");
    } finally {
      runningRef.current = false;
      setRunning(false);
      window.dispatchEvent(new Event("paper-updated"));
    }
  }
  useEffect(() => { startRef.current = startResearch; });
  useEffect(() => {
    const minutes = Number(auto);
    if (!minutes) return;
    const timer = setInterval(() => void startRef.current(), minutes * 60_000);
    return () => clearInterval(timer);
  }, [auto]);

  async function loadHistory() {
    try {
      const res = await fetch("/api/research", { cache: "no-store" });
      const data: unknown = await res.json();
      if (res.ok && Array.isArray(data) && data.every(isRun)) setHistory(data);
      else setError("Research history is unavailable.");
    } catch {
      setError("Research history could not be reached.");
    }
  }

  function openRun(item: ResearchRun) {
    queue.current = []; setSpeaker(null); setRun(item); setError(null);
    setLines((item.dialogue ?? []).filter(isLine));
    setAgents(Object.fromEntries(AGENTS.map((a) => [a.id, { state: "done" as AgentState, task: "" }])) as typeof IDLE);
    if (item.budget) { setBudget(String(item.budget)); setBudgetCur("USDT"); }
  }

  const verdict = findPayload<Verdict>(run, "verdict");
  const desk = findPayload<Desk>(run, "options_desk");
  const quant = findPayload<Quant>(run, "quant");
  const charts = (run as (ResearchRun & { charts?: ChartSeries[] }) | null)?.charts ?? [];
  const working = Object.values(agents).filter((a) => a.state === "working").length;

  return (
    <>
      <section className="surface-card office-card" aria-label="AI office">
        <div className="card-heading">
          <div><span className="eyebrow">THE AI OFFICE</span><h2>Your research team at work</h2></div>
          <span className="quiet-badge">{running ? `${working} working` : "Research only · no orders"}</span>
        </div>

        <div className="office-controls">
          <label>Futures coin ({coins.length} available)
            <input list="futures-coins" value={coin} onChange={(e) => setCoin(e.target.value.toUpperCase())}
              disabled={running} placeholder="BTC, SOL, DOGE…" aria-invalid={!coinOk} style={{ minWidth: 150 }} />
            <datalist id="futures-coins">{coins.map((c) => <option key={c} value={c} />)}</datalist>
          </label>
          <label>My amount
            <span className="amount-with-currency">
              <input type="number" min="1" step="any" inputMode="decimal" value={budget} aria-label="My amount"
                onChange={(e) => setBudget(e.target.value)} disabled={running} />
              <select aria-label="Amount currency" value={budgetCur} onChange={(e) => setBudgetCur(e.target.value as "USDT" | "INR")} disabled={running}>
                <option value="USDT">USDT</option><option value="INR">INR</option>
              </select>
            </span>
          </label>
          <label>Re-run automatically
            <select value={auto} onChange={(e) => setAuto(e.target.value)}>
              <option value="0">Off</option><option value="5">Every 5 min</option>
              <option value="15">Every 15 min</option><option value="60">Every hour</option>
            </select>
          </label>
          <button type="button" className="office-primary" onClick={() => void startResearch()} disabled={running || aiBusy}>
            {running ? "Team is working…" : "Charts & signal pies"}
          </button>
          <button type="button" className="office-ghost" onClick={() => void startResearch(true)} disabled={running || aiBusy}>
            Charts + AI review
          </button>
          <button type="button" className="office-ghost" onClick={() => void reviewWithAI()} disabled={running || aiBusy}>
            {aiBusy ? "AI reviewing…" : "AI review only"}
          </button>
          <button type="button" className="office-ghost" onClick={() => void loadHistory()} disabled={running}>Recent runs</button>
        </div>
        {auto !== "0" && <p className="options-foot">Auto-run is on: the agents are plain code, so re-running costs no AI tokens, only CoinDCX and news requests. The page must stay open.</p>}
        <p className="options-foot">New research results are temporary and are not saved to history. Recent runs contains older saved results. Charts and signal pies are rule-based. AI review sends public spot indicators to your strategist&apos;s provider and may use quota. It does not send account data or place orders.</p>
        {error && <p role="alert" className="research-error">{error}</p>}
        {aiError && <p role="alert" className="research-error">{aiError}</p>}
        {fxNote && <p className="options-foot">{fxNote}</p>}
        {history && (
          <div className="office-history">
            {history.length === 0 ? <span>No saved runs yet.</span> : history.map((h) => (
              <button type="button" key={h.conversation_id} onClick={() => openRun(h)}>
                {h.instrument.replace("B-", "").replace("_", "/")} · {new Date(h.timestamp).toLocaleString()}
              </button>
            ))}
          </div>
        )}

        <div className="office-layout">
          <div className="office-floor" aria-label="Office floor">
            <div className="office-row office-row-boss">
              <Desk a={AGENTS[0]} st={agents.orchestrator} speaking={speaker?.from_agent === "orchestrator"}
                listening={speaker?.to_agent === "orchestrator"} bubble={speaker} walk={walk}
                deskRef={(el) => { deskRefs.current.orchestrator = el; }} />
            </div>
            {[AGENTS.slice(1, 6), AGENTS.slice(6)].map((group, row) => (
              <div className="office-row" key={row} style={{ gridTemplateColumns: `repeat(${group.length}, minmax(0, 1fr))` }}>
                {group.map((a) => (
                  <Desk key={a.id} a={a} st={agents[a.id]} speaking={speaker?.from_agent === a.id}
                    listening={speaker?.to_agent === a.id} bubble={speaker} walk={walk}
                    deskRef={(el) => { deskRefs.current[a.id] = el; }} />
                ))}
              </div>
            ))}
          </div>

          <aside className="office-chat" aria-label="Team conversation" aria-live="polite">
            <h3>Team chat</h3>
            <div className="office-chat-list">
              {lines.length === 0 && <p className="office-chat-empty">Start chart research to watch the team work.</p>}
              {lines.map((l, i) => (
                <div className="chat-line" key={`${l.timestamp}-${i}`}>
                  <div className="chat-who"><b>{NAME[l.from_agent] ?? l.from_agent}</b><span>→ {NAME[l.to_agent] ?? l.to_agent}</span></div>
                  <p>{l.text}</p>
                </div>
              ))}
              <div ref={chatEnd} />
            </div>
          </aside>
        </div>
      </section>

      {aiReview && <article className="surface-card">
        <span className="eyebrow">AI REVIEW · {aiReview.coin} · {aiReview.provider} / {aiReview.model}</span>
        <h2>{aiReview.review.action.toUpperCase()} · spot market</h2>
        <p>{aiReview.review.summary}</p><p><b>Timing:</b> {aiReview.review.timing}</p>
        <ul className="plan-notes">{aiReview.review.risks.map((risk, i) => <li key={i}>{risk}</li>)}</ul>
        <p className="options-foot">Spot indicators retrieved {new Date(aiReview.as_of).toLocaleString()}. AI can be wrong; this is not financial advice or an order.</p>
      </article>}
      {verdict && run && <VerdictCard v={verdict} instrument={run.instrument} budget={Number(run.budget ?? budget) || 100} />}
      {run && <p className="options-foot">Prices and charts: CoinDCX {(run as ResearchRun & { price_source?: string }).price_source === "spot" ? "spot" : "perpetual futures"} candles (USDT-margined; INR-margined futures trade the same contract).</p>}
      {charts.length > 0 && <PriceCharts series={charts} />}
      {quant && <QuantCard q={quant} />}
      {desk && <OptionsCard d={desk} />}
      {run && Object.keys(run.errors).length > 0 && (
        <p className="research-limitation">Some sources had problems: {Object.entries(run.errors).map(([k, v]) => `${k} (${v})`).join("; ")}</p>
      )}
      {run && (
        <details className="office-evidence">
          <summary>Detailed evidence from every agent</summary>
          <EvidenceDetails run={run} />
        </details>
      )}
    </>
  );
}
