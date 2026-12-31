"use client";

import { Compass, Target } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ResearchOffice } from "@/components/research-office";

type Rating = "realistic" | "stretch" | "very_risky" | "unrealistic";
type Combo = { coin: string; strategy: string; leverage: number; hit_rate: number; ruin_rate: number; median_multiple: number; p10_multiple: number; p90_multiple: number; windows: number };
type LeverageAnalysis = { leverage: number; top: Combo[]; comparisons: Combo[]; limitations: string[] };
type Allocation = { coin: string; action: "long" | "short"; leverage: number; capital: number; price_usdt: number; estimated_quantity: number };
type AllocationPlan = { currency: "USDT" | "INR"; positions: Allocation[]; cash: number; unavailable_coins: string[]; as_of: string; note: string };
type Scenario = { label: string; principal: number; days: number; required_return_pct: number; conservative_hit_rate: number; ruin_rate: number; rating: Rating };
type GoalReport = {
  kind: "goal"; rating: Rating; headline: string; required_return_pct: number; required_per_day_pct: number; conservative_hit_rate: number;
  best_combo_hit_rate: number; ruin_rate: number; typical_outcome_pct: number; worst_tenth_pct: number; top: Combo[]; scenarios: Scenario[];
  advice: string[]; calls?: Call[]; realistic_target: number; can_start: boolean; can_practice: boolean; coins: string[]; windows: number; assumptions: string[];
  leverage_analysis: LeverageAnalysis | null; allocation: AllocationPlan | null;
};
type Call = { coin: string; action: "long" | "short" | "wait"; leverage: number; strategy: string; trend: "up" | "down" | "sideways"; reason: string };
type Trend = { coin: string; price: number; change_7d_pct: number; change_30d_pct: number; above_50d_average: boolean; trend: "up" | "down" | "sideways" };
type Outlook = {
  kind: "outlook"; stance: "bullish" | "bearish" | "mixed"; headline: string; days: number; positive_rate: number; ruin_rate: number;
  typical_outcome_pct: number; worst_tenth_pct: number; best_tenth_pct: number; expected_amount: number; trends: Trend[]; top: Combo[];
  advice: string[]; calls?: Call[]; can_start: boolean; can_practice: boolean; coins: string[]; windows: number; assumptions: string[];
  leverage_analysis: LeverageAnalysis | null; allocation: AllocationPlan | null;
};
type Report = GoalReport | Outlook;
type Mode = "paper" | "live_assist";
type Currency = "USDT" | "INR";
type Asked = { start: number; target: number | null; days: number; mode: Mode; currency: Currency; coins: string; analysisLeverages: number[] };

const isRec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const money = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 0 });
const amount = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 });
const quantity = (v: number) => v.toLocaleString(undefined, { maximumSignificantDigits: 8 });
const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
const signed = (v: number, d = 1) => `${v >= 0 ? "+" : ""}${v.toFixed(d)}%`;
const LABEL: Record<Rating, string> = { realistic: "Realistic", stretch: "A stretch", very_risky: "Very risky", unrealistic: "Unrealistic" };
const MAX_DAYS = 180;
const STANCE = { bullish: "Market leaning up", bearish: "Market leaning down", mixed: "Mixed market" } as const;

function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: Array<[T, string]>; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" role="radio" aria-checked={value === v} className={value === v ? "on" : ""} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

export function RunPlanner({ initialCoin = "", initialMode = "paper" }: { initialCoin?: string; initialMode?: Mode }) {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>(initialMode);
  const [currency, setCurrency] = useState<Currency>("USDT");
  const [withGoal, setWithGoal] = useState(true);
  const [start, setStart] = useState("5000");
  const [target, setTarget] = useState("13000");
  const [days, setDays] = useState("7");
  const [coins, setCoins] = useState<string[]>(initialCoin ? [initialCoin.toUpperCase()] : []);
  const [coinInput, setCoinInput] = useState("");
  const [availableCoins, setAvailableCoins] = useState<string[] | null>(null);
  const [coinError, setCoinError] = useState<string | null>(null);
  const [analysisLeverages, setAnalysisLeverages] = useState<number[]>([2]);
  const [name, setName] = useState("");
  const [interval, setIntervalMin] = useState("5");
  const [budget, setBudget] = useState("2");
  const [report, setReport] = useState<Report | null>(null);
  const [asked, setAsked] = useState<Asked | null>(null);
  const [researchSequence, setResearchSequence] = useState(0);
  const [busy, setBusy] = useState<"research" | "start" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ack, setAck] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/futures-coins", { cache: "no-store", signal: controller.signal })
      .then(async (res) => {
        const data: unknown = await res.json();
        if (!res.ok || !isRec(data) || !Array.isArray(data.coins) || !data.coins.every((c: unknown) => typeof c === "string")) {
          throw new Error("Coin list unavailable.");
        }
        setAvailableCoins(data.coins);
      })
      .catch(() => { if (!controller.signal.aborted) setCoinError("Coin list unavailable. Reload the page to try again."); });
    return () => controller.abort();
  }, []);

  function addCoins() {
    const additions = coinInput.toUpperCase().split(/[\s,]+/).filter(Boolean);
    if (!additions.length) return;
    if (!availableCoins) { setCoinError("The futures coin list is unavailable."); return; }
    const invalid = additions.filter((coin) => !availableCoins.includes(coin));
    if (invalid.length) { setCoinError(`Not active CoinDCX USDT futures coins: ${invalid.join(", ")}.`); return; }
    const next = [...new Set([...coins, ...additions])];
    if (next.length > 6) { setCoinError("Choose at most 6 coins."); return; }
    setCoins(next); setCoinInput(""); setCoinError(null);
  }

  const coinList = coins;
  const nums = { start: Number(start), target: withGoal ? Number(target) : null, days: Number(days) };
  const daysOk = Number.isInteger(nums.days) && nums.days >= 1 && nums.days <= MAX_DAYS;
  const valid = nums.start > 0 && daysOk && (nums.target === null || nums.target > nums.start)
    && !coinInput.trim() && (coins.length === 0 || !!availableCoins && coins.every((coin) => availableCoins.includes(coin)));
  const current: Asked = { ...nums, mode, currency, coins: coinList.join(","), analysisLeverages };
  const stale = !!report && !!asked && (JSON.stringify(asked) !== JSON.stringify(current) || !!coinInput.trim() || !valid);

  async function research() {
    setResearchSequence((sequence) => sequence + 1);
    setBusy("research"); setError(null); setReport(null); setAck(false);
    try {
      const res = await fetch("/api/team/goals/research", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start_amount: nums.start, target_amount: nums.target, days: nums.days, mode, currency, coins: coinList, analysis_leverages: analysisLeverages }),
      });
      const data: unknown = await res.json().catch(() => null);
      if (res.ok && isRec(data) && (data.kind === "goal" || data.kind === "outlook")) { setReport(data as unknown as Report); setAsked(current); }
      else setError(isRec(data) && typeof data.detail === "string" ? data.detail : "The research could not be completed.");
    } catch { setError("The research service could not be reached."); } finally { setBusy(null); }
  }

  async function begin() {
    if (!asked) return;
    setBusy("start"); setError(null);
    try {
      const res = await fetch("/api/team/goals/start", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          start_amount: asked.start, target_amount: asked.target, days: asked.days, mode: asked.mode, coins: asked.coins.split(",").filter(Boolean),
          name: name.trim(), currency: asked.currency, margin_currency: asked.currency, interval_minutes: Number(interval),
          max_ai_cost_usd: Number(budget) || 2, acknowledge_risk: ack,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as { session?: { id: string }; session_id?: string; detail?: unknown };
      if (res.ok && data.session?.id) { router.push(`/session/${data.session.id}`); return; }
      setError(typeof data.detail === "string" ? data.detail : "The run could not be started.");
      if (data.session_id) setError(`${typeof data.detail === "string" ? data.detail : "Limit reached."} Open your runs to stop one.`);
    } catch { setError("The AI team service could not be reached."); }
    setBusy(null);
  }

  const cur = currency;
  return (
    <div className="planner-grid">
      <article className="surface-card planner-form" aria-label="Run setup">
        <div className="planner-row">
          <span className="field-label">Trade with</span>
          <Segmented label="Account" value={mode} onChange={setMode} options={[["paper", "Paper money (mock)"], ["live_assist", "My real account"]]} />
        </div>
        <div className="planner-row">
          <span className="field-label">Currency</span>
          <select aria-label="Currency" className="currency-select" value={currency} onChange={(e) => setCurrency(e.target.value as Currency)}>
            <option value="USDT">USDT</option>
            <option value="INR">INR (₹)</option>
          </select>
          <small className="field-hint">{mode === "live_assist" ? `Trades from your ${currency} futures wallet.` : currency === "INR" ? "Paper money is held in USDT and shown in INR at the live CoinDCX rate." : "Paper money in USDT."}</small>
        </div>
        <div className="planner-row">
          <span className="field-label">Goal</span>
          <Segmented label="Goal" value={withGoal ? "goal" : "none"} onChange={(v) => setWithGoal(v === "goal")}
            options={[["goal", "With a target"], ["none", "No goal · follow the market"]]} />
        </div>
        <div className="office-controls">
          <label>I have ({cur})<input type="number" min="1" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          {withGoal && <label>I want ({cur})<input type="number" min="1" value={target} onChange={(e) => setTarget(e.target.value)} /></label>}
          <label>{withGoal ? "Within (days)" : "Horizon (days)"}<input type="number" min="1" max={MAX_DAYS} value={days} onChange={(e) => setDays(e.target.value)} /></label>
        </div>
        <div className="planner-row">
          <label>Futures coins (optional, up to 6)
            <input list="run-futures-coins" value={coinInput} placeholder="BTC, ETH, SOL"
              onChange={(e) => setCoinInput(e.target.value.toUpperCase())}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addCoins(); } }} />
          </label>
          <datalist id="run-futures-coins">{availableCoins?.map((coin) => <option key={coin} value={coin} />)}</datalist>
          <button type="button" className="office-ghost" onClick={addCoins} disabled={!availableCoins || !coinInput.trim()}>Add coins</button>
          <div className="run-tags" aria-label="Selected coins">
            {coins.map((coin) => <button type="button" className="tag" key={coin}
              onClick={() => setCoins((current) => current.filter((value) => value !== coin))}
              aria-label={`Remove ${coin}`}>{coin} ×</button>)}
          </div>
          <small className="field-hint">Add tickers separated by commas or spaces. Selected coins only; leave empty to scout the market. Existing positions may still be managed.</small>
          {coinInput.trim() && <small className="field-hint">Add the entered coins before researching.</small>}
          {coinError && <p className="research-error" role="alert">{coinError}</p>}
        </div>
        <p className="options-foot">The dollar budget covers reported costs only. Gemini charges are excluded; its calls still count toward the run&apos;s call limit. Check Google billing separately.</p>
        <fieldset className="leverage-choices">
          <legend>Historical leverage comparison · choose up to 3</legend>
          {[1, 2, 3, 5, 25, 30, 50, 75, 100].map((n) => <label key={n}>
            <input type="checkbox" checked={analysisLeverages.includes(n)}
              disabled={analysisLeverages.includes(n) ? analysisLeverages.length === 1 : analysisLeverages.length >= 3}
              onChange={() => setAnalysisLeverages((current) => current.includes(n) ? current.filter((value) => value !== n) : [...current, n].sort((a, b) => a - b))} />
            {n}x
          </label>)}
        </fieldset>
        <p className="options-foot">Analysis only. Run risk limits do not change. At high leverage, small moves can liquidate a position; daily-candle estimates are unreliable.</p>
        {!daysOk && <p className="options-foot">Pick between 1 and {MAX_DAYS} days. Longer horizons leave too few past windows in ~1000 days of history to judge fairly.</p>}
        {daysOk && (nums.start <= 0 || (nums.target !== null && nums.target <= nums.start)) && <p className="options-foot">Enter a positive starting amount and a higher target.</p>}
        {availableCoins && coins.some((coin) => !availableCoins.includes(coin)) && <p className="research-error" role="alert">Remove coins that are not active CoinDCX USDT futures.</p>}
        <button type="button" className="office-primary wide" disabled={!!busy || !valid} onClick={() => void research()}>
          {busy === "research" ? "Researching…" : withGoal ? "Research this goal" : "Read the market"}
        </button>
        {error && <p className="research-error" role="alert">{error}</p>}
      </article>

      <aside className="surface-card planner-explain">
        <span className="eyebrow">HOW IT WORKS</span>
        <ol className="steps">
          <li><b>Research.</b> The team replays its strategies over ~1000 days of CoinDCX futures data, with fees, slippage and liquidation.</li>
          <li><b>{withGoal ? "Verdict." : "Trend read."}</b> {withGoal ? "You get an honest rating of the goal and what would make it more realistic." : "Without a target, the team reads the trend of each coin and trades with it — no catch-up risk."}</li>
          <li><b>Run.</b> {mode === "paper" ? "The run gets its own paper account, so several runs never mix." : "Orders are proposed as tickets; nothing is sent until you approve it on the Trade desk."}</li>
        </ol>
        <p className="options-foot">You can keep up to 5 runs active and look back at every run later.</p>
      </aside>

      {(busy === "research" || report) && <ResearchOffice key={researchSequence} withGoal={busy === "research" ? withGoal : asked?.target != null}
        days={busy === "research" ? nums.days : asked?.days ?? nums.days}
        coins={busy === "research" ? coinList : asked?.coins.split(",").filter(Boolean) ?? []}
        analysisLeverages={busy === "research" ? analysisLeverages : asked?.analysisLeverages ?? analysisLeverages}
        complete={busy !== "research"} />}

      {report && (
        <section className={`surface-card goal-report ${report.kind === "goal" ? `gr-${report.rating}` : `go-${report.stance}`}`} aria-live="polite">
          {stale && <p className="research-limitation">You changed the setup. Run the research again to refresh this report.</p>}
          {report.kind === "goal" ? <GoalView r={report} cur={asked?.currency ?? cur} days={asked?.days ?? 0} /> : <OutlookView r={report} cur={asked?.currency ?? cur} />}

          <div className="goal-start">
            {report.can_start || (asked?.mode === "paper" && report.can_practice) ? (
              <>
                <h4>{report.can_start ? "Start this run" : "This goal is not recommended"}</h4>
                <p>{asked?.mode === "live_assist"
                  ? "The team will watch the market with your real balance and propose orders as tickets. Nothing is sent until you approve each one."
                  : report.kind === "outlook" ? "The team will trade a fresh paper account with the trend, only when a trade clearly pays after fees."
                  : report.can_start ? "The team will trade a fresh paper account toward this goal and pause when it is reached or time runs out."
                  : "You can still practise it on paper. The risk limits stay the same: the team will not take extra risk to catch up."}</p>
                {!report.can_start && <label className="check-row"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                  I understand this goal is {report.kind === "goal" ? LABEL[report.rating].toLowerCase() : "risky"} and I am only practising.</label>}
                <div className="office-controls">
                  <label>Run name<input type="text" maxLength={80} placeholder="Auto" value={name} onChange={(e) => setName(e.target.value)} /></label>
                  <label>Check the market every<select value={interval} onChange={(e) => setIntervalMin(e.target.value)}><option value="1">1 minute</option><option value="5">5 minutes</option><option value="10">10 minutes</option></select></label>
                  <label>AI budget (USD)<input type="number" min="0.05" max="50" step="0.5" value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
                  <button type="button" className="office-primary" disabled={!!busy || stale || (!report.can_start && !ack)} onClick={() => void begin()}>
                    {busy === "start" ? "Starting…" : asked?.mode === "live_assist" ? "Start real-account run" : "Start paper run"}
                  </button>
                </div>
              </>
            ) : (
              <><h4>This goal is not offered on a real account</h4><p>Adjust the goal using the options above, or switch to paper money to practise it.</p></>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function GoalView({ r, cur, days }: { r: GoalReport; cur: string; days: number }) {
  return (
    <>
      <div className="goal-head">
        <span className={`rate-big rb-${r.rating}`}><Target size={15} /> {LABEL[r.rating]}</span>
        <div><h3>{r.headline}</h3>
          <p>Needs <b>+{money(r.required_return_pct)}%</b> in {days} day(s), about <b>{r.required_per_day_pct.toFixed(1)}% per day</b> compounded. A realistic target is about <b>{money(r.realistic_target)} {cur}</b>.</p></div>
      </div>
      <div className="kpi-strip">
        <div><small>Chance it was reached</small><strong>{pct(r.conservative_hit_rate, 1)}</strong></div>
        <div><small>Best strategy hit rate</small><strong>{pct(r.best_combo_hit_rate, 1)}</strong></div>
        <div><small>Lose half or more</small><strong className="neg">{pct(r.ruin_rate, 1)}</strong></div>
        <div><small>Typical outcome</small><strong className={r.typical_outcome_pct >= 0 ? "pos" : "neg"}>{signed(r.typical_outcome_pct)}</strong></div>
        <div><small>Worst tenth</small><strong className="neg">{r.worst_tenth_pct.toFixed(1)}%</strong></div>
      </div>
      <Calls calls={r.calls} />
      <Allocations plan={r.allocation} />
      <h4>What the team advises</h4>
      <ul className="plan-notes advice">{r.advice.map((a) => <li key={a}>{a}</li>)}</ul>
      <h4>What would change the answer</h4>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Option</th><th>Start ({cur})</th><th>Days</th><th>Return needed</th><th>Hit rate</th><th>Lose half+</th><th>Verdict</th></tr></thead>
        <tbody>{r.scenarios.map((s) => (
          <tr key={s.label}><td>{s.label}</td><td>{money(s.principal)}</td><td>{s.days}</td><td>+{money(s.required_return_pct)}%</td>
            <td>{pct(s.conservative_hit_rate, 1)}</td><td>{pct(s.ruin_rate, 1)}</td><td><span className={`rate-pill rp-${s.rating}`}>{LABEL[s.rating]}</span></td></tr>))}</tbody>
      </table></div>
      <Combos top={r.top} coins={r.coins} windows={r.windows} assumptions={r.assumptions} plan={r.allocation} calls={r.calls} />
      <Sensitivity analysis={r.leverage_analysis} />
    </>
  );
}

function OutlookView({ r, cur }: { r: Outlook; cur: string }) {
  return (
    <>
      <div className="goal-head">
        <span className={`rate-big ro-${r.stance}`}><Compass size={15} /> {STANCE[r.stance]}</span>
        <div><h3>{r.headline}</h3>
          <p>No target set, so the team follows the trend. Over {r.days} day(s) the typical result moved the money to about <b>{money(r.expected_amount)} {cur}</b>.</p></div>
      </div>
      <div className="kpi-strip">
        <div><small>Ended above start</small><strong>{pct(r.positive_rate, 1)}</strong></div>
        <div><small>Typical outcome</small><strong className={r.typical_outcome_pct >= 0 ? "pos" : "neg"}>{signed(r.typical_outcome_pct)}</strong></div>
        <div><small>Best tenth</small><strong className="pos">{signed(r.best_tenth_pct)}</strong></div>
        <div><small>Worst tenth</small><strong className="neg">{r.worst_tenth_pct.toFixed(1)}%</strong></div>
        <div><small>Lose half or more</small><strong className="neg">{pct(r.ruin_rate, 1)}</strong></div>
      </div>
      <h4>Coin trends</h4>
      <div className="trend-tiles">{r.trends.map((t) => (
        <div key={t.coin} className={`trend-tile t-${t.trend}`}>
          <strong>{t.coin}</strong><span className="trend-badge">{t.trend}</span>
          <small>7d <b className={t.change_7d_pct >= 0 ? "pos" : "neg"}>{signed(t.change_7d_pct)}</b> · 30d <b className={t.change_30d_pct >= 0 ? "pos" : "neg"}>{signed(t.change_30d_pct)}</b></small>
          <small>{t.above_50d_average ? "Above" : "Below"} its 50-day average</small>
        </div>))}</div>
      <Calls calls={r.calls} />
      <Allocations plan={r.allocation} />
      <h4>What the team advises</h4>
      <ul className="plan-notes advice">{r.advice.map((a) => <li key={a}>{a}</li>)}</ul>
      <Combos top={r.top} coins={r.coins} windows={r.windows} assumptions={r.assumptions} plan={r.allocation} calls={r.calls} />
      <Sensitivity analysis={r.leverage_analysis} />
    </>
  );
}

const ACTION = { long: "Long · buy", short: "Short · sell", wait: "Wait · stay in cash" } as const;

function Calls({ calls }: { calls?: Call[] }) {
  if (!calls?.length) return null;
  return (
    <>
      <h4>What the team would do right now</h4>
      <p className="options-foot">Long = profit if the price rises. Short = profit if it falls (futures let you sell first). Wait = no trade until the strategy and the trend agree.</p>
      <div className="call-tiles">{calls.map((c) => (
        <div key={c.coin} className={`call-tile c-${c.action}`}>
          <div className="call-head"><strong>{c.coin}</strong><span className="call-badge">{ACTION[c.action]}</span>
            {c.action !== "wait" && <span className="tag">{c.leverage}x</span>}</div>
          <small>{c.reason}</small>
        </div>))}</div>
      <p className="options-foot">A paper or real run re-checks this every cycle with live prices, news and the risk agent, so the actual trade can differ.</p>
    </>
  );
}

const COLUMN_HELP: Array<[string, string]> = [
  ["Coin · strategy", "The coin and the trading rule tested, e.g. \"EMA 10/30 trend (long/short)\" goes long when the 10-day average is above the 30-day one and short when below."],
  ["Lev.", "Leverage used in the test. 2x doubles both gains and losses and brings liquidation closer."],
  ["Hit rate", "Share of past windows ending at or above your target (for no-goal runs: ending above the start)."],
  ["Lost half+", "Share of past windows that ended with half the money or less. This is the \"ruin\" risk."],
  ["Typical", "The median result: half of the past windows did better, half did worse."],
  ["Bad (10th pct)", "A bad case: 1 window in 10 ended worse than this."],
];

function Allocations({ plan }: { plan: AllocationPlan | null }) {
  if (!plan) return null;
  return (
    <>
      <h4>Illustrative capital split</h4>
      <p className="options-foot">{plan.note} Quotes fetched {new Date(plan.as_of).toLocaleString()}.</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Coin</th><th>Illustrative action</th><th>Margin ({plan.currency})</th><th>Leverage</th><th>Futures price (USDT)</th><th>Estimated quantity</th></tr></thead>
        <tbody>{plan.positions.map((p) => <tr key={p.coin}>
          <td>{p.coin}</td><td>{p.action === "long" ? "Long / buy" : "Short / sell first"}</td>
          <td>{amount(p.capital)}</td><td>{p.leverage}x</td><td>{quantity(p.price_usdt)}</td><td>~{quantity(p.estimated_quantity)} {p.coin}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="options-foot">Unallocated cash: {amount(plan.cash)} {plan.currency}.
        {plan.unavailable_coins.length > 0 && ` Could not estimate a position for: ${plan.unavailable_coins.join(", ")}.`}</p>
    </>
  );
}

function Combos({ top, coins, windows, assumptions, plan, calls }: {
  top: Combo[]; coins: string[]; windows: number; assumptions: string[]; plan: AllocationPlan | null; calls?: Call[];
}) {
  return (
    <>
      <details className="verdict-details"><summary>Leading strategies ({coins.join(", ")}; {windows.toLocaleString()} historical windows)</summary>
        <div className="options-table-wrap"><table className="options-table">
          <thead><tr>{COLUMN_HELP.map(([h, help]) => <th key={h} title={help}>{h}</th>)}<th>Example margin</th><th>Estimated quantity</th></tr></thead>
          <tbody>{top.map((c) => {
            const call = calls?.find((item) => item.coin === c.coin && item.strategy === c.strategy && item.leverage === c.leverage && item.action !== "wait");
            const position = call && plan?.positions.find((item) => item.coin === c.coin);
            return (
            <tr key={`${c.coin}${c.strategy}${c.leverage}`}><td>{c.coin} · {c.strategy}</td><td>{c.leverage}x</td><td>{pct(c.hit_rate, 1)}</td>
              <td>{pct(c.ruin_rate, 1)}</td><td>{((c.median_multiple - 1) * 100).toFixed(1)}%</td><td>{((c.p10_multiple - 1) * 100).toFixed(1)}%</td>
              <td>{position ? `${amount(position.capital)} ${plan?.currency}` : "—"}</td><td>{position ? `~${quantity(position.estimated_quantity)} ${position.coin}` : "—"}</td></tr>);
          })}</tbody>
        </table></div>
        <dl className="column-help">{COLUMN_HELP.map(([h, help]) => <div key={h}><dt>{h}</dt><dd>{help}</dd></div>)}</dl>
        <p className="options-foot">Ranked by hit rate minus the chance of losing half. Quantities are shown only for the matching current call; repeated strategies are not separate allocations.</p>
      </details>
      <details className="verdict-details"><summary>Assumptions and limits</summary><ul className="plan-notes">{assumptions.map((a) => <li key={a}>{a}</li>)}</ul></details>
    </>
  );
}

function Sensitivity({ analysis }: { analysis: LeverageAnalysis | null }) {
  if (!analysis) return null;
  return (
    <details className="verdict-details" open>
      <summary>Historical leverage comparison · analysis only</summary>
      <ul className="plan-notes">{analysis.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
      <p className="options-foot">Up to six leading strategies are shown separately at each selected leverage; the leaders can differ between leverage levels.</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr>{COLUMN_HELP.map(([h, help]) => <th key={h} title={help}>{h}</th>)}</tr></thead>
        <tbody>{(analysis.comparisons ?? analysis.top).map((c) => <tr key={`${c.coin}${c.strategy}${c.leverage}`}>
          <td>{c.coin} · {c.strategy}</td><td>{c.leverage}x</td><td>{pct(c.hit_rate, 1)}</td>
          <td>{pct(c.ruin_rate, 1)}</td><td>{((c.median_multiple - 1) * 100).toFixed(1)}%</td><td>{((c.p10_multiple - 1) * 100).toFixed(1)}%</td>
        </tr>)}</tbody>
      </table></div>
    </details>
  );
}
