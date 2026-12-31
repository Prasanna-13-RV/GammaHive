"use client";

import { useCallback, useEffect, useState } from "react";

type Open = {
  id: string; pair: string; venue: string; side: string; leverage: number; qty: number; entry_price: number; margin: number;
  stop: number | null; target: number | null; liquidation: number | null; mark_price: number | null; trail_pct?: number | null;
  unrealized_pnl: number; unrealized_pct: number; source: string;
};
type Trade = {
  id: string; pair: string; venue: string; side: string; leverage: number; entry_price: number; exit_price: number;
  closed_at: string; reason: string; gross_pnl: number; fees: number; funding: number; net_pnl: number; return_pct: number; source: string;
};
type Paper = {
  starting_cash: number; cash: number; equity: number; return_pct: number; unrealized_pnl: number; open: Open[]; trades: Trade[];
  stats: { closed: number; win_rate_pct: number | null; net_pnl: number; fees: number; funding: number; best: number | null; worst: number | null };
  settings: { spot_fee_pct: number; futures_fee_pct: number; slippage_pct: number; funding_pct_8h: number };
};

const money = (v: number | null | undefined, d = 2) =>
  typeof v === "number" && Number.isFinite(v) ? `${v < 0 ? "−" : ""}${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d })}` : "—";
const price = (v: number | null | undefined) =>
  typeof v === "number" && Number.isFinite(v)
    ? v.toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 1 ? 2 : Math.abs(v) >= 0.01 ? 4 : 8 })
    : "—";
const signed = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`;

function isPaper(v: unknown): v is Paper {
  return typeof v === "object" && v !== null && "equity" in v && "open" in v && "trades" in v && "stats" in v;
}

/** Without sessionId: the manual practice account. With sessionId: that run's own account, read-only (the run trades it). */
export function PaperTrading({ sessionId, currency = "USDT", fx = 1 }: { sessionId?: string; currency?: "USDT" | "INR"; fx?: number } = {}) {
  const readOnly = !!sessionId;
  const [data, setData] = useState<Paper | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cash, setCash] = useState("1000");

  const call = useCallback(async (method: "GET" | "POST", body?: Record<string, unknown>) => {
    setBusy(true);
    try {
      if (readOnly && method !== "GET") return;
      const res = await fetch(readOnly ? `/api/team/sessions/${sessionId}/paper` : "/api/paper", {
        method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined, cache: "no-store",
      });
      const json: unknown = await res.json().catch(() => ({}));
      if (res.ok && isPaper(json)) { setData(json); setError(null); }
      else setError(typeof json === "object" && json !== null && "detail" in json ? String((json as { detail: unknown }).detail) : "Paper trading is unavailable.");
    } catch {
      setError("Paper trading could not be reached.");
    } finally {
      setBusy(false);
    }
  }, [readOnly, sessionId]);

  useEffect(() => {
    void call("GET");
    const refresh = () => void call("GET");
    window.addEventListener("paper-updated", refresh);
    const timer = setInterval(refresh, 60_000);  // re-checks stops/targets against fresh prices
    return () => { window.removeEventListener("paper-updated", refresh); clearInterval(timer); };
  }, [call]);

  return (
    <article className="surface-card paper-card" aria-label="Paper trading">
      <div className="card-heading">
        <div><span className="eyebrow">{readOnly ? "THIS RUN'S PAPER ACCOUNT · NOTHING IS BOUGHT" : "MOCK TRADING · NOTHING IS BOUGHT"}</span><h2>{readOnly ? "Run account" : "Practice account"}</h2></div>
        <button type="button" className="office-ghost" disabled={busy} onClick={() => void call("GET")}>{busy ? "Updating…" : "Refresh"}</button>
      </div>
      {!readOnly && <p className="options-foot">Research-office paper trades appear here. Trading runs have separate accounts on each run&apos;s page.</p>}
      {error && <p className="research-error">{error}</p>}
      {data && (
        <>
          <div className="paper-kpis">
            <div><small>Equity</small><strong>{money(data.equity)} USDT</strong>{currency === "INR" && <small>≈ ₹{(data.equity * fx).toLocaleString(undefined, { maximumFractionDigits: 0 })}</small>}</div>
            <div><small>Return</small><strong className={data.return_pct >= 0 ? "pos" : "neg"}>{signed(data.return_pct)}%</strong></div>
            <div><small>Free cash</small><strong>{money(data.cash)}</strong></div>
            <div><small>Open P&amp;L</small><strong className={data.unrealized_pnl >= 0 ? "pos" : "neg"}>{signed(data.unrealized_pnl)}</strong></div>
            <div><small>Closed trades</small><strong>{data.stats.closed}{data.stats.win_rate_pct !== null ? ` · ${data.stats.win_rate_pct.toFixed(0)}% won` : ""}</strong></div>
            <div><small>Fees + funding paid</small><strong>{money(data.stats.fees + data.stats.funding)}</strong></div>
          </div>
          <h3 className="plan-title">Open positions</h3>
          {data.open.length === 0 ? <p className="pie-empty">{readOnly ? "None right now. The team opens positions only when a trade clearly pays after fees." : "None. Use “Paper-trade this” in the AI research office."}</p> : (
            <div className="options-table-wrap"><table className="options-table">
              <thead><tr><th>Position</th><th>Entry</th><th>Now</th><th>Stop / Target</th><th>Liquidation</th><th>P&amp;L (after costs)</th><th /></tr></thead>
              <tbody>{data.open.map((p) => (
                <tr key={p.id}>
                  <td><b>{p.side.toUpperCase()}</b> {p.pair.replace("B-", "").replace("_", "/")}<small>{p.venue} · {p.leverage}x · margin {money(p.margin)}</small></td>
                  <td>{price(p.entry_price)}</td><td>{price(p.mark_price)}</td>
                  <td>{price(p.stop)} / {price(p.target)}{p.trail_pct ? <small>trailing {p.trail_pct}%</small> : null}</td><td>{price(p.liquidation)}</td>
                  <td className={p.unrealized_pnl >= 0 ? "pos" : "neg"}>{signed(p.unrealized_pnl)}<small>{signed(p.unrealized_pct)}%</small></td>
                  <td>{!readOnly && <button type="button" className="office-ghost" disabled={busy} onClick={() => void call("POST", { action: "close", id: p.id })}>Close</button>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
          {data.trades.length > 0 && (
            <details className="verdict-details" open><summary>Closed trades</summary>
              <div className="options-table-wrap"><table className="options-table">
                <thead><tr><th>Trade</th><th>Entry → exit</th><th>Why it closed</th><th>Gross</th><th>Costs</th><th>Net</th></tr></thead>
                <tbody>{data.trades.map((t) => (
                  <tr key={t.id}>
                    <td><b>{t.side.toUpperCase()}</b> {t.pair.replace("B-", "").replace("_", "/")}<small>{t.venue} · {t.leverage}x{t.source === "verdict" ? " · from verdict" : ""}</small></td>
                    <td>{price(t.entry_price)} → {price(t.exit_price)}</td><td>{t.reason}</td>
                    <td>{signed(t.gross_pnl)}</td><td>−{money(t.fees + t.funding)}</td>
                    <td className={t.net_pnl >= 0 ? "pos" : "neg"}>{signed(t.net_pnl)}<small>{signed(t.return_pct)}%</small></td>
                  </tr>))}</tbody>
              </table></div>
            </details>
          )}
          <p className="options-foot">
            Assumed costs: futures fee {data.settings.futures_fee_pct}% and spot fee {data.settings.spot_fee_pct}% per side, slippage {data.settings.slippage_pct}% against you
            on market fills and stop-outs, funding {data.settings.funding_pct_8h}% per 8h on futures. Stops and targets are checked on 15-minute
            candles plus the live price, assuming the worst if a bar touches both; a liquidation loses the whole margin. Prices come from spot candles,
            so futures fills are approximate. Check your real fee tier.
          </p>
          {!readOnly && <div className="paper-reset">
            <label>Start over with <input type="number" min="10" value={cash} onChange={(e) => setCash(e.target.value)} /> USDT</label>
            <button type="button" className="office-ghost" disabled={busy}
              onClick={() => { if (window.confirm("Erase all paper positions and history and start over?")) void call("POST", { action: "reset", starting_cash: Number(cash) }); }}>Reset paper account</button>
          </div>}
        </>
      )}
    </article>
  );
}
