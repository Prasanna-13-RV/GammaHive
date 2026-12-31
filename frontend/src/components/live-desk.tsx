"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

type Status = {
  enabled: boolean; key_configured: boolean; max_margin_usdt: number; max_leverage: number; ticket_minutes: number;
  max_price_drift_pct: number; allow_cross_margin?: boolean; free_balance: Record<string, number | null>;
};
type Quote = {
  pair: string; price: number; status: string; taker_fee_pct: number; min_notional: number | null; max_leverage: number; exchange_max_leverage?: number | null;
  price_step: number | null; quantity_step: number | null;
};
type TicketData = {
  id: string; kind: "open" | "exit" | "adjust"; margin_type?: string; fx_rate?: number | null; old_stop?: number | null; old_target?: number | null; pair: string; side: "long" | "short"; margin_currency: string; order_type: string;
  limit_price: number | null; leverage: number; margin: number; margin_usdt: number; quantity: number; notional_usdt: number;
  quote_price: number; stop: number | null; target: number | null; fee_usdt: number; slippage_usdt: number; cost_pct: number;
  breakeven_price: number; liquidation_estimate: number | null; loss_at_stop_usdt: number | null; profit_at_target_usdt: number | null;
  net_reward_risk: number | null; risk_pct_of_balance: number | null; balance_usdt: number | null; position_id: string | null;
  warnings: string[]; note: string; source: string; created_at: string; expires_at: string;
};
type Result = { state: string; steps: string[]; order_id: string | null; position_id: string | null; error: string | null };
type Row = { id: string; status: string; ticket: TicketData; result: Result | null; created_at: string; decided_at: string | null };
type Position = {
  id?: string; pair: string; margin_currency: string; size: number; avg_price: number; liquidation_price: number | null;
  locked_margin: number | null; leverage: number | null; price: number | null; unrealized_pnl_gross: number | null; pnl_pct_of_margin: number | null;
  stop_loss_trigger?: number | null; take_profit_trigger?: number | null; margin_type?: string | null;
};

const isRec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const px = (v: number | null | undefined) => typeof v === "number" && Number.isFinite(v)
  ? v.toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 1 ? 2 : Math.abs(v) >= 0.01 ? 4 : 8 }) : "—";
const usd = (v: number | null | undefined, d = 2) => typeof v === "number" && Number.isFinite(v)
  ? `${v < 0 ? "−" : ""}${Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })}` : "—";
const qty = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: v >= 100 ? 2 : 6 });
const sym = (pair: string) => pair.replace("B-", "").replace("_USDT", "");

async function call(path: string, method: "GET" | "POST" = "GET", body?: unknown): Promise<{ ok: boolean; status: number; data: unknown }> {
  try {
    const res = await fetch(`/api/live/${path}`, {
      method, cache: "no-store", headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : method === "POST" ? "{}" : undefined,
    });
    return { ok: res.ok, status: res.status, data: await res.json().catch(() => null) };
  } catch {
    return { ok: false, status: 0, data: null };
  }
}
const detail = (d: unknown, fallback: string) => (isRec(d) && typeof d.detail === "string" ? d.detail : fallback);

const STATE_TEXT: Record<string, { tone: "good" | "warn" | "bad"; text: string }> = {
  filled_protected: { tone: "good", text: "Order placed. Stop-loss and take-profit are set on the exchange." },
  filled_unprotected: { tone: "bad", text: "ORDER PLACED BUT NOT PROTECTED. Close the position or set a stop on CoinDCX now." },
  limit_placed: { tone: "warn", text: "Limit order placed and waiting to fill." },
  exited: { tone: "good", text: "Exit order sent." },
  adjusted: { tone: "good", text: "Stop-loss and take-profit updated on the exchange." },
  failed: { tone: "bad", text: "Nothing was ordered." },
  unknown: { tone: "bad", text: "OUTCOME UNKNOWN. The order may or may not exist. Check CoinDCX before doing anything else." },
};

function Countdown({ to }: { to: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const s = Math.round((new Date(to).getTime() - now) / 1000);
  return <>{s <= 0 ? "expired" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`}</>;
}

function TicketCard({ row, status, live, onChange, onError }: {
  row: Row; status: Status | null; live: number | null; onChange: (r: Row) => void; onError: (m: string | null) => void;
}) {
  const t = row.ticket;
  const [ack, setAck] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiReview, setAiReview] = useState<{ rating: number; summary: string; suggestions: string[]; provider: string; model: string } | null>(null);
  const [confirmedReview, setConfirmedReview] = useState(false);
  const pending = row.status === "pending";
  const expired = new Date(t.expires_at).getTime() < Date.now() && pending;
  const drift = live && t.quote_price ? (live / t.quote_price - 1) * 100 : null;
  const symbol = sym(t.pair);
  const exit = t.kind === "exit";
  const adjust = t.kind === "adjust";
  const result = row.result;
  const tone = result ? STATE_TEXT[result.state]?.tone ?? "warn" : "warn";

  async function act(path: string, body?: unknown) {
    setBusy(true); onError(null);
    const r = await call(`tickets/${t.id}/${path}`, "POST", body);
    setBusy(false);
    if (r.ok && isRec(r.data) && "ticket" in r.data) onChange(r.data as unknown as Row);
    else onError(detail(r.data, "That did not work."));
  }

  async function reviewWithAI() {
    setBusy(true); onError(null);
    const r = await call(`tickets/${t.id}/review`, "POST");
    setBusy(false);
    if (r.ok && isRec(r.data) && isRec(r.data.review) && typeof r.data.review.rating === "number" &&
        typeof r.data.review.summary === "string" && Array.isArray(r.data.review.suggestions) &&
        r.data.review.suggestions.every((item: unknown) => typeof item === "string") &&
        typeof r.data.provider === "string" && typeof r.data.model === "string") {
      setAiReview({ rating: r.data.review.rating, summary: r.data.review.summary,
        suggestions: r.data.review.suggestions as string[], provider: r.data.provider, model: r.data.model });
      setConfirmedReview(false);
    } else onError(detail(r.data, "AI review is unavailable."));
  }

  return (
    <article className={`surface-card ticket-card ${exit ? "is-exit" : t.side === "long" ? "is-long" : "is-short"}`} aria-label="Order ticket">
      <div className="card-heading">
        <div><span className="eyebrow">{exit ? "CLOSE POSITION" : adjust ? "MOVE THE STOP" : "ORDER TICKET"} · REAL MONEY · {t.source.startsWith("session:") ? "PROPOSED BY YOUR AI TEAM" : "CREATED BY YOU"}</span>
          <h2>{exit ? "Close" : adjust ? "Move the stop-loss on" : t.side === "long" ? "Buy (long)" : "Sell (short)"} {symbol}{t.kind === "open" && ` · ${t.leverage}x`}{t.margin_type === "crossed" && " · CROSS margin"}</h2></div>
        <span className={`ticket-status st-${row.status}`}>{row.status}</span>
      </div>
      {t.note && <p className="options-foot">Reason given: {t.note}</p>}

      <div className="ticket-grid">
        <div><small>{t.order_type === "limit" ? "Limit price" : "Market price when reviewed"}</small><strong>{px(t.limit_price ?? t.quote_price)}</strong>
          {live !== null && pending && <em className={Math.abs(drift ?? 0) > (status?.max_price_drift_pct ?? 0.5) ? "neg" : ""}>live {px(live)} ({(drift ?? 0) >= 0 ? "+" : ""}{(drift ?? 0).toFixed(2)}%)</em>}</div>
        <div><small>Size</small><strong>{qty(t.quantity)} {symbol}</strong><em>worth {usd(t.notional_usdt)} USDT</em></div>
        {t.kind === "open" && <div><small>Margin you put up</small><strong>{usd(t.margin, 2)} {t.margin_currency}</strong>{t.margin_currency === "INR" && <em>≈ {usd(t.margin_usdt)} USDT at {t.fx_rate?.toLocaleString(undefined, { maximumFractionDigits: 2 })} INR per USDT</em>}</div>}
        {adjust && <div><small>Stop-loss</small><strong>{px(t.old_stop)} → {px(t.stop)}</strong><em>only ever tightened, never loosened</em></div>}
        {adjust && <div><small>Take-profit</small><strong>{px(t.target)}</strong>{t.old_target && t.old_target !== t.target && <em>was {px(t.old_target)}</em>}</div>}
        {!adjust && <div><small>Trading costs (round trip)</small><strong>{usd(t.fee_usdt + t.slippage_usdt, 3)} USDT</strong><em>{t.cost_pct.toFixed(3)}% of size · fees + slippage</em></div>}
        {t.kind === "open" && <div><small>Break-even price</small><strong>{px(t.breakeven_price)}</strong><em>the price must pass this to profit</em></div>}
        {t.kind === "open" && <div><small>Liquidation (estimate)</small><strong className="neg">{t.margin_type === "crossed" ? "no fixed price" : px(t.liquidation_estimate)}</strong><em>{t.margin_type === "crossed" ? "your whole futures wallet backs this trade" : "isolated margin; the exchange value governs"}</em></div>}
        {t.kind === "open" && <div><small>Stop-loss</small><strong>{px(t.stop)}</strong><em className="neg">estimated loss at stop −{usd(t.loss_at_stop_usdt)} USDT</em></div>}
        {t.kind === "open" && <div><small>Take-profit</small><strong>{px(t.target)}</strong><em className="pos">estimated profit at target +{usd(t.profit_at_target_usdt)} USDT</em></div>}
        {t.kind === "open" && <div><small>Reward : risk (after costs)</small><strong>{t.net_reward_risk?.toFixed(2)} : 1</strong>{t.risk_pct_of_balance !== null && <em>risks {t.risk_pct_of_balance.toFixed(1)}% of your free balance</em>}</div>}
        {exit && <div><small>Result if closed now (before fees)</small><strong className={(t.profit_at_target_usdt ?? 0) >= 0 ? "pos" : "neg"}>{usd(t.profit_at_target_usdt)} USDT</strong></div>}
      </div>
      {t.warnings.length > 0 && <ul className="ticket-warnings">{t.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      {t.kind === "open" && <p className="options-foot">Stops and targets are not guaranteed fills. Slippage, gaps, fees, funding or liquidation can make the actual result worse than estimated.</p>}

      {pending && !expired && (
        <div className="ticket-confirm">
          <p><b>{adjust ? "This changes the stop-loss on your real CoinDCX position." : "This sends a real order to your CoinDCX account."}</b> The ticket expires in <b><Countdown to={t.expires_at} /></b>. If the price moves more than {status?.max_price_drift_pct ?? 0.5}% the order is refused.</p>
          <p>Step 1: request an AI review. Your order details, including the balance shown above, are sent to your selected strategist provider and may incur charges. The rating is not a prediction or a guarantee.</p>
          <button type="button" className="office-ghost" disabled={busy} onClick={() => void reviewWithAI()}>{busy ? "Working…" : "Get AI order review"}</button>
          {aiReview && <div className="ticket-ai-review" role="status">
            <strong>Risk-profile rating: {aiReview.rating}/5 · {aiReview.provider} / {aiReview.model}</strong>
            <p>{aiReview.summary}</p>
            <ul>{aiReview.suggestions.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>
            {!confirmedReview && <button type="button" className="office-ghost" onClick={() => setConfirmedReview(true)}>I have reviewed this — continue</button>}
          </div>}
          {confirmedReview && <>
          <p>Step 2: confirm the order details yourself. You will be asked once more before anything is sent.</p>
          <label className="check-row"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I have read the numbers above and I understand I can lose this money.</label>
          <label className="check-row">Type <b>{symbol}</b> to confirm
            <input className="confirm-input" value={typed} onChange={(e) => setTyped(e.target.value.toUpperCase())} placeholder={symbol} autoComplete="off" /></label>
          {status && !status.enabled && <p className="research-error">Live trading is switched off by the server administrator. You can still review tickets.</p>}
          <div className="session-controls">
            <button type="button" className="live-go" disabled={busy || !ack || typed !== symbol || !status?.enabled}
              onClick={() => { if (window.confirm(`Final confirmation: send this ${exit ? "close" : adjust ? "stop change" : `${t.side} order`} for ${symbol} to CoinDCX with real money?`)) void act("approve", { confirm: ack, typed }); }}>{busy ? "Sending to CoinDCX…" : exit ? "Approve and close position" : adjust ? "Approve and move the stop" : "Approve and place real order"}</button>
          </div>
          </>}
          <button type="button" className="office-ghost" disabled={busy} onClick={() => void act("decline")}>Decline</button>
        </div>
      )}
      {pending && expired && <p className="research-error">This ticket expired. Create a new one so you review current prices.</p>}

      {result && (
        <div className={`ticket-result res-${tone}`}>
          <strong>{STATE_TEXT[result.state]?.text ?? result.state}</strong>
          <ol>{result.steps.map((s) => <li key={s}>{s}</li>)}</ol>
          {result.error && <p>{result.error}</p>}
          {result.order_id && <small>Order id {result.order_id}</small>}
          {result.state === "limit_placed" && (
            <button type="button" className="office-primary" disabled={busy} onClick={() => void act("protect")}>Once it has filled: set stop-loss and take-profit</button>
          )}
        </div>
      )}
    </article>
  );
}

export function LiveDesk() {
  const [status, setStatus] = useState<Status | null>(null);
  const [coins, setCoins] = useState<string[]>(["BTC", "ETH", "SOL"]);
  const [coin, setCoin] = useState("BTC");
  const [mc, setMc] = useState<"USDT" | "INR">("USDT");
  const [side, setSide] = useState<"long" | "short">("long");
  const [margin, setMargin] = useState("20");
  const [leverage, setLeverage] = useState(2);
  const [orderType, setOrderType] = useState<"market" | "limit">("market");
  const [marginType, setMarginType] = useState<"isolated" | "crossed">("isolated");
  const wantTicket = useRef<string | null>(null);
  const [limit, setLimit] = useState("");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [qStop, setQStop] = useState("2.5");
  const [qTarget, setQTarget] = useState("5");
  const [quote, setQuote] = useState<Quote | null>(null);
  const [open, setOpen] = useState<Row | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [positions, setPositions] = useState<{ status: string; message: string | null; positions: Position[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [team, setTeam] = useState<{ label: string; score: number; confidence: number; headline: string; side: "long" | "short" | null; stop: number | null; target: number | null; leverage: number | null; margin: number; currency: "USDT" | "INR"; pair: string } | null>(null);
  const [teamBusy, setTeamBusy] = useState(false);
  const firstPrice = useRef<number | null>(null);
  const pair = `B-${coin.trim().toUpperCase()}_USDT`;
  const coinOk = coins.includes(coin.trim().toUpperCase());

  const loadStatus = useCallback(async () => { const r = await call("status"); if (r.ok && isRec(r.data)) setStatus(r.data as unknown as Status); }, []);
  const loadRows = useCallback(async () => { const r = await call("tickets"); if (r.ok && Array.isArray(r.data)) setRows(r.data as Row[]); }, []);
  const loadPositions = useCallback(async () => { const r = await call("positions"); if (r.ok && isRec(r.data)) setPositions(r.data as unknown as { status: string; message: string | null; positions: Position[] }); }, []);

  useEffect(() => {  // links from the account review: /live?ticket=..&coin=..&side=..&stop=..&target=..
    const q = new URLSearchParams(window.location.search);
    wantTicket.current = q.get("ticket");
    const c = q.get("coin"); if (c && /^[A-Za-z0-9]{1,15}$/.test(c)) setCoin(c.toUpperCase());
    const sd = q.get("side"); if (sd === "long" || sd === "short") setSide(sd);
    const st = Number(q.get("stop")), tg = Number(q.get("target"));
    if (st > 0) setStop(String(st)); if (tg > 0) setTarget(String(tg));
  }, []);
  useEffect(() => {
    if (!wantTicket.current) return;
    const hit = rows.find((r) => r.id === wantTicket.current);
    if (hit) { setOpen(hit); wantTicket.current = null; }
  }, [rows]);

  useEffect(() => {
    void loadStatus(); void loadRows(); void loadPositions();
    void (async () => {
      try {
        const res = await fetch("/api/futures-coins", { cache: "no-store" });
        const d: unknown = await res.json();
        if (res.ok && isRec(d) && Array.isArray(d.coins)) setCoins(d.coins.filter((c: unknown): c is string => typeof c === "string"));
      } catch { /* keep the short list */ }
    })();
    const a = setInterval(() => void loadRows(), 8000), b = setInterval(() => void loadPositions(), 8000), c = setInterval(() => void loadStatus(), 30000);
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); };
  }, [loadStatus, loadRows, loadPositions]);

  useEffect(() => {
    if (!coinOk) { setQuote(null); return; }
    firstPrice.current = null; setTeam(null);
    let alive = true;
    const tick = async () => {
      const r = await call(`quote?pair=${pair}&margin_currency=${mc}`);
      if (alive && r.ok && isRec(r.data)) {
        const q = r.data as unknown as Quote;
        setQuote(q);
        if (firstPrice.current === null) firstPrice.current = q.price;
      }
    };
    void tick();
    const t = setInterval(() => void tick(), 3000);
    return () => { alive = false; clearInterval(t); };
  }, [pair, mc, coinOk]);

  const cap = quote ? Math.min(status?.max_leverage ?? 3, quote.max_leverage) : status?.max_leverage ?? 3;
  useEffect(() => { if (leverage > cap) setLeverage(cap); }, [cap, leverage]);

  function brackets(stopPct: number, targetPct: number) {
    if (!quote) return;
    const entry = orderType === "limit" && Number(limit) > 0 ? Number(limit) : quote.price;
    const k = side === "long" ? 1 : -1;
    const round = (v: number) => String(Number(v.toPrecision(6)));
    setStop(round(entry * (1 - k * stopPct / 100))); setTarget(round(entry * (1 + k * targetPct / 100)));
  }

  async function review() {
    setBusy(true); setError(null);
    const r = await call("tickets", "POST", {
      pair, side, margin_currency: mc, margin: Number(margin), leverage, order_type: orderType, margin_type: marginType,
      limit_price: orderType === "limit" ? Number(limit) : null, stop: Number(stop), target: Number(target),
    });
    setBusy(false);
    if (r.ok && isRec(r.data) && "ticket" in r.data) { setOpen(r.data as unknown as Row); void loadRows(); }
    else {
      const d = isRec(r.data) ? r.data.detail : null;
      setError(typeof d === "string" ? d : Array.isArray(d) ? "Please fill in every field with valid numbers." : "The ticket could not be created.");
    }
  }

  async function askTeam() {
    setTeamBusy(true); setError(null);
    const requestedPair = pair, requestedMargin = Number(margin), requestedCurrency = mc;
    if (!(requestedMargin > 0) || !Number.isFinite(requestedMargin)) {
      setError("Enter a valid margin before requesting research.");
      setTeamBusy(false);
      return;
    }
    try {
      const res = await fetch("/api/research-stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pair: requestedPair, budget: requestedMargin, budget_currency: requestedCurrency }) });
      if (!res.ok || !res.body) { setError("The team could not be reached."); return; }
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { done, value } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl: number;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
          if (!line) continue;
          try {
            const ev: unknown = JSON.parse(line);
            if (isRec(ev) && ev.type === "result" && isRec(ev.run) && Array.isArray(ev.run.messages)) {
              const m = (ev.run.messages as Array<Record<string, unknown>>).find((x) => x.sender_agent === "verdict");
              if (m && isRec(m.payload)) {
                const p = m.payload as Record<string, unknown>;
                const action = String(p.action ?? "");
                const plan = Array.isArray(p.plans) ? p.plans.find((item: unknown) =>
                  isRec(item) && item.venue === "futures" && item.fit !== "avoid") : null;
                setTeam({ label: String(p.label), score: Number(p.score), confidence: Number(p.confidence), headline: String(p.headline),
                  side: action.includes("buy") ? "long" : action.includes("sell") ? "short" : null,
                  stop: isRec(plan) && typeof plan.stop === "number" ? plan.stop : null,
                  target: isRec(plan) && typeof plan.target === "number" ? plan.target : null,
                  leverage: isRec(plan) && typeof plan.leverage === "number" ? plan.leverage : null,
                  margin: requestedMargin, currency: requestedCurrency, pair: requestedPair });
              }
            }
          } catch { /* skip a bad line */ }
        }
      }
    } catch { setError("The team could not be reached."); } finally { setTeamBusy(false); }
  }
  function useTeamPlan() {
    if (!team?.side || !team.stop || !team.target || !team.leverage) return;
    if (team.pair !== pair) { setError("The selected coin changed. Request research again."); return; }
    if (team.leverage > cap) { setError("The suggested leverage exceeds the current safety or exchange limit. Review the plan manually."); return; }
    setSide(team.side);
    setMc(team.currency); setMargin(String(team.margin)); setLeverage(team.leverage);
    setStop(String(Number(team.stop.toPrecision(6))));
    setTarget(String(Number(team.target.toPrecision(6))));
  }

  async function closeTicket(p: Position) {
    if (!p.id) return;
    setError(null);
    const r = await call(`positions/${p.id}/close-ticket`, "POST");
    if (r.ok && isRec(r.data) && "ticket" in r.data) { setOpen(r.data as unknown as Row); void loadRows(); }
    else setError(detail(r.data, "Could not prepare the exit."));
  }
  async function adjustStop(p: Position) {
    if (!p.id) return;
    const entered = window.prompt(`New stop-loss price for your ${p.size > 0 ? "long" : "short"} ${sym(p.pair)} (current price ${px(p.price)}). It can only be tightened.`, p.stop_loss_trigger ? String(p.stop_loss_trigger) : "");
    const stopPrice = Number(entered);
    if (!entered || !(stopPrice > 0)) return;
    setError(null);
    const r = await call(`positions/${p.id}/adjust-ticket`, "POST", { stop: stopPrice, target: p.take_profit_trigger ?? null });
    if (r.ok && isRec(r.data) && "ticket" in r.data) { setOpen(r.data as unknown as Row); void loadRows(); }
    else setError(detail(r.data, "Could not prepare the stop change."));
  }
  function updateRow(r: Row) { setOpen(r); setRows((prev) => prev.map((x) => (x.id === r.id ? r : x))); void loadRows(); void loadPositions(); void loadStatus(); }

  const pendingFromAi = rows.filter((r) => r.status === "pending" && r.ticket.source.startsWith("session:") && new Date(r.ticket.expires_at).getTime() > Date.now());
  const change = quote && firstPrice.current ? (quote.price / firstPrice.current - 1) * 100 : null;
  const marginNum = Number(margin);

  return (
    <>
      <section className={`surface-card live-banner ${status?.enabled ? "on" : "off"}`} aria-label="Live trading status">
        <div><span className="eyebrow">REAL MONEY · EVERY ORDER NEEDS YOUR APPROVAL</span>
          <h2>{status ? (status.enabled ? "Live trading is enabled" : "Live trading is switched off") : "Checking…"}</h2></div>
        {status && (
          <div className="live-facts">
            <span>CoinDCX key: <b>{status.key_configured ? "connected" : "not set"}</b></span>
            <span>Free USDT futures: <b>{status.free_balance.USDT == null ? "—" : usd(status.free_balance.USDT)}</b></span>
            <span>Free INR futures: <b>{status.free_balance.INR == null ? "—" : usd(status.free_balance.INR)}</b></span>
            <span>Safety caps: <b>{status.max_margin_usdt} USDT margin · {status.max_leverage}x</b></span>
          </div>
        )}
        {status && !status.enabled && <p className="options-foot">You can build and review tickets, but the server administrator must enable real orders.</p>}
        {status && !status.key_configured && <p className="research-error">Add your CoinDCX API key and secret in <Link href="/settings">Settings</Link>. Real orders require trading permission; keep withdrawals off.</p>}
      </section>

      {pendingFromAi.length > 0 && (
        <section className="surface-card ai-waiting" aria-label="Proposed by your AI team">
          <div className="card-heading"><div><span className="eyebrow">WAITING FOR YOU</span><h2>Your AI team proposed {pendingFromAi.length} order(s)</h2></div></div>
          {pendingFromAi.map((r) => (
            <div className="proposal" key={r.id}><div><strong>{r.ticket.kind === "exit" ? "Close" : r.ticket.side === "long" ? "Buy" : "Sell short"} {sym(r.ticket.pair)}</strong>
              <p>{r.ticket.note || "No reason given."} · expires in <Countdown to={r.ticket.expires_at} /></p></div>
              <button type="button" className="office-primary" onClick={() => setOpen(r)}>Review</button></div>
          ))}
        </section>
      )}

      {error && <p className="research-error" role="alert">{error}</p>}

      <section className="surface-card" aria-label="Build an order">
        <div className="card-heading"><div><span className="eyebrow">STEP 1 · BUILD THE ORDER</span><h2>New futures order</h2></div>
          <span className="quiet-badge">Live prices · updates every 3 s</span></div>
        <div className="desk-top">
          <div className="desk-quote">
            <label>Coin ({coins.length} futures)
              <input list="live-coins" value={coin} onChange={(e) => setCoin(e.target.value.toUpperCase())} aria-invalid={!coinOk} />
              <datalist id="live-coins">{coins.map((c) => <option key={c} value={c} />)}</datalist></label>
            <div className="big-price">{quote ? px(quote.price) : "—"}<small> USDT</small></div>
            {change !== null && <span className={change >= 0 ? "pos" : "neg"}>{change >= 0 ? "+" : ""}{change.toFixed(3)}% since you opened this page</span>}
            {quote && <p className="options-foot">Taker fee {quote.taker_fee_pct}% per side · max leverage here {cap}x{quote.min_notional ? ` · minimum order ${quote.min_notional} USDT` : ""}{quote.status !== "active" ? ` · NOT TRADABLE (${quote.status})` : ""}</p>}
          </div>
          <div className="desk-team">
            <button type="button" className="office-ghost" disabled={teamBusy || !coinOk} onClick={() => void askTeam()}>{teamBusy ? "The team is looking…" : "Ask the research team about this coin"}</button>
            {team && (
              <div className={`team-view tv-${team.side ?? "wait"}`}>
                <strong>{team.label}</strong> · score {team.score > 0 ? "+" : ""}{team.score.toFixed(0)} · confidence {Math.round(team.confidence * 100)}%
                <p>{team.headline}</p>
                {team.side && team.stop && team.target && team.leverage ? <button type="button" className="office-primary" onClick={useTeamPlan}>Use futures plan</button> : <p className="options-foot">No complete futures plan is available. Waiting is a valid choice.</p>}
                <p className="options-foot">The plan uses your requested margin and a simplified historical signal. Review all values and current exchange limits before placing an order.</p>
              </div>
            )}
          </div>
        </div>

        <div className="order-form">
          <div className="seg" role="group" aria-label="Direction">
            <button type="button" className={side === "long" ? "on long" : ""} onClick={() => setSide("long")}>Buy / Long<small>profit if price rises</small></button>
            <button type="button" className={side === "short" ? "on short" : ""} onClick={() => setSide("short")}>Sell / Short<small>profit if price falls</small></button>
          </div>
          <label>Margin to put up
            <span className="with-unit"><input type="number" min="0" step="any" value={margin} onChange={(e) => setMargin(e.target.value)} />
              <select value={mc} onChange={(e) => setMc(e.target.value as "USDT" | "INR")}><option>USDT</option><option>INR</option></select></span></label>
          <label>Leverage: <b>{leverage}x</b>
            <input type="range" min="1" max={Math.max(cap, 1)} step="1" value={leverage} onChange={(e) => setLeverage(Number(e.target.value))} />
            <small className="options-foot">Position size ≈ {usd(marginNum * leverage, 0)} {mc}. Higher leverage means a smaller price move wipes out your margin.</small>
            <small className="options-foot">Max {cap}x: {quote?.exchange_max_leverage && quote.exchange_max_leverage > cap
              ? <>your effective safety limit (CoinDCX allows up to {quote.exchange_max_leverage}x on this coin). Adjust your limit in <Link href="/settings">Settings</Link>, within the server maximum.</>
              : quote ? <>the applicable safety or exchange limit.</> : <>your safety limit.</>}</small></label>
          <div className="seg" role="group" aria-label="Order type">
            <button type="button" className={orderType === "market" ? "on" : ""} onClick={() => setOrderType("market")}>Market<small>fills now at the live price</small></button>
            <button type="button" className={orderType === "limit" ? "on" : ""} onClick={() => setOrderType("limit")}>Limit<small>fills only at your price</small></button>
          </div>
          <div className="seg" role="group" aria-label="Margin mode">
            <button type="button" className={marginType === "isolated" ? "on" : ""} onClick={() => setMarginType("isolated")}>Isolated margin<small>you can lose only this margin</small></button>
            <button type="button" className={marginType === "crossed" ? "on short" : ""} disabled={!status?.allow_cross_margin || mc !== "USDT"} onClick={() => setMarginType("crossed")}
              title={mc !== "USDT" ? "CoinDCX supports cross margin on USDT futures only" : !status?.allow_cross_margin ? "Disabled by the server administrator" : ""}>Cross margin<small>{!status?.allow_cross_margin ? "disabled by server" : mc !== "USDT" ? "USDT only" : "whole wallet at risk"}</small></button>
          </div>
          {orderType === "limit" && <label>Limit price<input type="number" step="any" value={limit} onChange={(e) => setLimit(e.target.value)} /></label>}
          <label>Stop-loss price (required)<input type="number" step="any" value={stop} onChange={(e) => setStop(e.target.value)} /></label>
          <label>Take-profit price (required)<input type="number" step="any" value={target} onChange={(e) => setTarget(e.target.value)} /></label>
          <div className="quick-brackets">Quick fill: {[[1, 2], [1.5, 3], [2, 4]].map(([s, t]) => (
            <button type="button" className="office-ghost" key={s} onClick={() => brackets(s, t)}>stop {s}% · target {t}%</button>))}</div>
          <div className="quick-custom">
            <label>Custom stop %<input type="number" min="0.1" max="90" step="0.1" value={qStop} onChange={(e) => setQStop(e.target.value)} /></label>
            <label>Custom target %<input type="number" min="0.1" max="500" step="0.1" value={qTarget} onChange={(e) => setQTarget(e.target.value)} /></label>
            <button type="button" className="office-ghost" disabled={!quote || !(Number(qStop) > 0 && Number(qStop) < 100) || !(Number(qTarget) > 0)}
              onClick={() => brackets(Number(qStop), Number(qTarget))}>Apply</button>
          </div>
        </div>
        <button type="button" className="office-primary review-btn" disabled={busy || !coinOk || !(marginNum > 0) || !stop || !target} onClick={() => void review()}>
          {busy ? "Preparing…" : "Review order (nothing is sent yet)"}</button>
      </section>

      {open && <TicketCard key={open.id + open.status} row={open} status={status} live={quote && open.ticket.pair === pair ? quote.price : null} onChange={updateRow} onError={setError} />}

      <section className="surface-card" aria-label="Open positions">
        <div className="card-heading"><div><span className="eyebrow">YOUR REAL ACCOUNT</span><h2>Open futures positions</h2></div>
          <button type="button" className="office-ghost" onClick={() => void loadPositions()}>Refresh</button></div>
        {!positions ? <p>Loading…</p> : positions.status !== "connected" ? <p className="research-limitation">{positions.message ?? "Connect your CoinDCX key to see positions."}</p> :
          positions.positions.length === 0 ? <p className="pie-empty">No open positions.</p> : (
            <div className="options-table-wrap"><table className="options-table">
              <thead><tr><th>Position</th><th>Entry</th><th>Now</th><th>Stop / Target</th><th>Liquidation</th><th>P&amp;L (before fees)</th><th /></tr></thead>
              <tbody>{positions.positions.map((p) => (
                <tr key={`${p.pair}-${p.margin_currency}`}>
                  <td><b>{p.size > 0 ? "LONG" : "SHORT"}</b> {sym(p.pair)}<small>{qty(Math.abs(p.size))} · {p.leverage ?? "?"}x · {p.margin_currency} margin{p.margin_type ? ` · ${p.margin_type}` : ""}{p.margin_currency === "INR" ? " (margin figures in USDT)" : ""}</small></td>
                  <td>{px(p.avg_price)}</td><td>{px(p.price)}</td><td>{p.stop_loss_trigger ? px(p.stop_loss_trigger) : <b className="neg">none</b>} / {px(p.take_profit_trigger)}</td><td>{px(p.liquidation_price)}</td>
                  <td className={(p.unrealized_pnl_gross ?? 0) >= 0 ? "pos" : "neg"}>{usd(p.unrealized_pnl_gross)}{p.pnl_pct_of_margin !== null && <small>{p.pnl_pct_of_margin.toFixed(1)}% of margin</small>}</td>
                  <td><button type="button" className="office-ghost" onClick={() => void adjustStop(p)}>Move stop…</button> <button type="button" className="office-ghost" onClick={() => void closeTicket(p)}>Close…</button></td>
                </tr>))}</tbody>
            </table></div>
          )}
      </section>

      <section className="surface-card" aria-label="Recent tickets">
        <div className="card-heading"><div><span className="eyebrow">HISTORY</span><h2>Recent order tickets</h2></div></div>
        {rows.length === 0 ? <p className="pie-empty">No tickets yet.</p> : (
          <div className="options-table-wrap"><table className="options-table">
            <thead><tr><th>When</th><th>Ticket</th><th>Status</th><th>Outcome</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id}>
                <td>{new Date(r.created_at).toLocaleString()}</td>
                <td><b>{r.ticket.kind === "exit" ? "CLOSE" : r.ticket.side.toUpperCase()}</b> {sym(r.ticket.pair)}<small>{r.ticket.kind === "open" ? `${r.ticket.leverage}x · ${usd(r.ticket.margin)} ${r.ticket.margin_currency}` : ""}{r.ticket.source.startsWith("session:") ? " · AI proposal" : ""}</small></td>
                <td><span className={`ticket-status st-${r.status}`}>{r.status}</span></td>
                <td>{r.result ? (STATE_TEXT[r.result.state]?.text ?? r.result.state) : "—"}</td>
                <td><button type="button" className="office-ghost" onClick={() => setOpen(r)}>Open</button></td>
              </tr>))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
