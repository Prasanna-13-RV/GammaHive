"use client";

import { useCallback, useEffect, useState } from "react";

type Flag = { severity: "high" | "medium" | "info"; text: string };
type Audit = {
  id: string; pair: string; margin_currency: string; side: "long" | "short"; size: number; leverage: number | null; entry: number;
  price: number | null; liquidation: number | null; liq_distance_pct: number | null; stop: number | null; target: number | null;
  pnl_gross: number | null; pnl_pct_of_margin: number | null; verdict: "keep" | "review" | "wrong"; flags: Flag[]; call: string | null;
};
type HoldingRow = { currency: string; wallet: string; value_usdt: number; share_pct: number; call: string | null; comment: string };
type Suggestion = {
  id: string; priority: 1 | 2 | 3; action: string; title: string; reason: string; pair: string | null; to_pair: string | null;
  side: "long" | "short" | null; position_id: string | null; new_stop: number | null; new_target: number | null;
  stop: number | null; target: number | null; source: "rules" | "ai";
};
type Report = {
  generated_at: string; status: "connected" | "not_configured" | "error"; message: string | null; total_usdt: number | null;
  positions: Audit[]; holdings: HoldingRow[]; suggestions: Suggestion[]; summary: string;
  ai: { used?: boolean; provider?: string; model?: string; cost_usd?: number; premium_requests?: number; note?: string };
};
const isRec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const sym = (pair: string) => pair.replace("B-", "").replace("_USDT", "");
const px = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v)
  ? v.toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 1 ? 2 : 6 }) : "—");
const VERDICT = { keep: "Keep", review: "Look at it", wrong: "Looks wrong" } as const;
const ACTION_LABEL: Record<string, string> = {
  close: "Prepare close ticket", rotate: "Prepare close + review the new idea", set_stop: "Prepare stop-loss ticket",
  trail_stop: "Prepare trailing-stop ticket", hedge: "Review this hedge", open_idea: "Review this idea on the Trade desk",
};

async function live(path: string, body?: unknown): Promise<{ ok: boolean; data: unknown }> {
  try {
    const res = await fetch(`/api/live/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
    return { ok: res.ok, data: await res.json().catch(() => null) };
  } catch { return { ok: false, data: null }; }
}

export function AccountAdvisor() {
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async (force: boolean) => {
    setLoading(true); setError(null);
    try {
      const res = await fetch("/api/team/advisor/review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ force }) });
      const data: unknown = await res.json().catch(() => null);
      if (res.ok && isRec(data) && typeof data.status === "string") setReport(data as unknown as Report);
      else setError(isRec(data) && typeof data.detail === "string" ? data.detail : "The review could not be completed.");
    } catch { setError("The review service could not be reached."); } finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(false); }, [load]);   // runs by itself as soon as the account is linked

  async function act(s: Suggestion) {
    setError(null);
    const tab = window.open("about:blank", "_blank");
    const idea = s.pair || s.to_pair ? new URLSearchParams({
      coin: sym((s.action === "rotate" ? s.to_pair : s.pair) ?? ""), side: s.side ?? "long",
      stop: String(s.stop ?? ""), target: String(s.target ?? ""),
    }) : new URLSearchParams();
    let ticket: string | null = null;
    if ((s.action === "close" || s.action === "rotate") && s.position_id) {
      const r = await live(`positions/${s.position_id}/close-ticket`);
      if (!r.ok || !isRec(r.data) || typeof r.data.id !== "string") { tab?.close(); setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "Could not prepare the ticket."); return; }
      ticket = r.data.id;
    } else if ((s.action === "set_stop" || s.action === "trail_stop") && s.position_id && s.new_stop) {
      const r = await live(`positions/${s.position_id}/adjust-ticket`, { stop: s.new_stop, target: s.new_target, note: s.title });
      if (!r.ok || !isRec(r.data) || typeof r.data.id !== "string") { tab?.close(); setError(isRec(r.data) && typeof r.data.detail === "string" ? r.data.detail : "Could not prepare the ticket."); return; }
      ticket = r.data.id;
    }
    const params = new URLSearchParams(s.action === "set_stop" || s.action === "trail_stop" || s.action === "close" ? {} : idea);
    if (ticket) params.set("ticket", ticket);
    const url = `/live?${params.toString()}`;
    if (tab) tab.location.href = url; else window.location.href = url;
  }

  async function learn() {
    setNote("Reading your closed real trades…");
    const res = await fetch("/api/team/advisor/learn", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const d: unknown = await res.json().catch(() => null);
    setNote(isRec(d) ? `${typeof d.message === "string" ? d.message : "Done."}${Array.isArray(d.closed) && d.closed.length ? ` ${d.closed.length} trade(s) reviewed, ${String(d.lessons_added ?? 0)} lesson(s) saved.` : ""}` : "That did not work.");
  }

  return (
    <article className="surface-card advisor-card" aria-label="Account review">
      <div className="card-heading">
        <div><span className="eyebrow">YOUR ACCOUNT, REVIEWED</span><h2>What the team sees in your CoinDCX account</h2></div>
        <div className="session-controls">
          <button type="button" className="office-ghost" onClick={() => void learn()}>Learn from my closed real trades</button>
          <button type="button" className="office-ghost" disabled={loading} onClick={() => void load(true)}>{loading ? "Reviewing…" : "Review again"}</button>
        </div>
      </div>
      {loading && !report && <p>Reading your account and checking each coin. This takes about 15 seconds…</p>}
      {error && <p className="research-error" role="alert">{error}</p>}
      {note && <p className="options-foot">{note}</p>}
      {report?.status === "not_configured" && <p className="research-limitation">{report.message}</p>}
      {report?.status === "error" && <p className="research-error">{report.message}</p>}
      {report?.status === "connected" && (
        <>
          <p className="advisor-summary">{report.summary}</p>
          <p className="options-foot">{report.ai.used ? `Written by AI (${report.ai.provider === "copilot_cli" ? "Copilot" : report.ai.provider === "gemini" ? "Gemini" : "Claude"} · ${report.ai.model}); every number comes from rules and live data.` : report.ai.note || "Rules only."}
            {" "}Nothing here changes your account: actions become tickets you approve on the Trade desk.</p>

          {report.suggestions.length > 0 && (
            <div className="sug-list">
              {report.suggestions.map((s) => (
                <div className={`sug sug-p${s.priority}`} key={s.id}>
                  <div className="sug-main">
                    <span className="sug-tag">{s.priority === 1 ? "Do first" : s.priority === 2 ? "Worth doing" : s.action === "open_idea" ? "Idea" : "FYI"}</span>
                    <strong>{s.title}</strong>
                    <p>{s.reason}</p>
                  </div>
                  {ACTION_LABEL[s.action] && (s.position_id || s.pair) && (
                    <button type="button" className={s.priority === 1 ? "office-primary" : "office-ghost"} onClick={() => void act(s)}>{ACTION_LABEL[s.action]}</button>
                  )}
                </div>
              ))}
            </div>
          )}

          <h3 className="plan-title">Your open futures positions</h3>
          {report.positions.length === 0 ? <p className="pie-empty">None open.</p> : (
            <div className="options-table-wrap"><table className="options-table">
              <thead><tr><th>Position</th><th>Verdict</th><th>Why</th><th>P&amp;L</th></tr></thead>
              <tbody>{report.positions.map((p) => (
                <tr key={p.id}>
                  <td><b>{p.side.toUpperCase()}</b> {sym(p.pair)}<small>{p.leverage ?? "?"}x · {p.margin_currency} margin · entry {px(p.entry)} · now {px(p.price)}</small></td>
                  <td><span className={`verdict-pill vp-${p.verdict}`}>{VERDICT[p.verdict]}</span></td>
                  <td>{p.flags.length === 0 ? "Aligned with the trend and protected." : <ul className="flag-list">{p.flags.map((f) => <li key={f.text} className={`fl-${f.severity}`}>{f.text}</li>)}</ul>}</td>
                  <td className={(p.pnl_gross ?? 0) >= 0 ? "pos" : "neg"}>{p.pnl_gross === null ? "—" : `${p.pnl_gross >= 0 ? "+" : "−"}${Math.abs(p.pnl_gross).toFixed(2)}`}{p.pnl_pct_of_margin !== null && <small>{p.pnl_pct_of_margin.toFixed(0)}% of margin</small>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
          {report.holdings.length > 0 && (
            <>
              <h3 className="plan-title">Your coin holdings</h3>
              <ul className="plan-notes">{report.holdings.map((h) => (
                <li key={`${h.wallet}${h.currency}`}><b>{h.currency}</b> ({h.wallet}) · {h.value_usdt.toLocaleString(undefined, { maximumFractionDigits: 0 })} USDT, {h.share_pct.toFixed(0)}% of your account. {h.comment}</li>))}</ul>
            </>
          )}
          <p className="options-foot">Reviewed {new Date(report.generated_at).toLocaleTimeString()}. Reviews are reused for a few minutes to save AI usage.</p>
        </>
      )}
    </article>
  );
}
