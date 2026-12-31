"use client";

import { useRef, useState, type FormEvent } from "react";

type Point = { timestamp: string; value: number; benchmark: number };
type Parameters = {
  pair: string; strategy: string; lookback: number; threshold: number; initial_cash: number;
  fee_rate: number; spread_rate: number; slippage_rate: number;
};
type StrategyVersion = { id: string; version: number; hypothesis: string; parameters: Parameters };
type Draft = { id: string; name: string; status: "draft"; versions: StrategyVersion[] };
type Segment = {
  start: string; end: string; total_return: number; benchmark_return: number;
  max_drawdown: number; completed_trades: number; win_rate: number | null;
  profit_factor: number | null; fees_paid: number; equity_curve: Point[];
};
type Report = {
  pair: string; strategy: string; in_sample: Segment; out_of_sample: Segment;
  limitations: string[]; paper_evaluation_eligible: false;
  data_source: string; retrieved_at: string; parameters: Record<string, number | string>;
  walk_forward: { training: Segment; test: Segment }[];
};
type WeeklyScan = {
  status: "completed" | "partial";
  retrieved_at: string;
  btc_four_week_return: number | null;
  rankings: { pair: string; one_week_return: number; four_week_return: number; daily_volatility: number; observed_at: string }[];
  errors: Record<string, string>;
  limitations: string[];
};
type OptimizationReport = {
  request: { template: Parameters; lookbacks: number[]; thresholds: number[] };
  retrieved_at: string;
  data_source: string;
  folds: { selected_lookback: number; selected_threshold: number; training: Segment; test: Segment }[];
  limitations: string[];
  paper_evaluation_eligible: false;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isSegment(value: unknown): value is Segment {
  if (!isRecord(value) || typeof value.start !== "string" || typeof value.end !== "string") return false;
  const finite = (item: unknown) => typeof item === "number" && Number.isFinite(item);
  return ["total_return", "benchmark_return", "max_drawdown", "completed_trades", "fees_paid"]
    .every((key) => finite(value[key])) &&
    (value.win_rate === null || finite(value.win_rate)) &&
    (value.profit_factor === null || finite(value.profit_factor)) &&
    Array.isArray(value.equity_curve) && value.equity_curve.length > 0 && value.equity_curve.every((point: unknown) =>
      isRecord(point) && typeof point.timestamp === "string" && finite(point.value) && finite(point.benchmark));
}

function isParameters(value: unknown): value is Parameters {
  return isRecord(value) && (value.pair === "B-BTC_USDT" || value.pair === "B-ETH_USDT") &&
    (value.strategy === "momentum" || value.strategy === "mean_reversion" || value.strategy === "volatility") &&
    ["lookback", "threshold", "initial_cash", "fee_rate", "spread_rate", "slippage_rate"]
      .every((key) => typeof value[key] === "number" && Number.isFinite(value[key]));
}

function isDraft(value: unknown): value is Draft {
  return isRecord(value) && typeof value.id === "string" && typeof value.name === "string" &&
    value.status === "draft" && Array.isArray(value.versions) && value.versions.every(isVersion);
}

function isVersion(value: unknown): value is StrategyVersion {
  return isRecord(value) && typeof value.id === "string" && typeof value.version === "number" &&
    typeof value.hypothesis === "string" && isParameters(value.parameters);
}

function isReport(value: unknown): value is Report {
  return isRecord(value) && typeof value.pair === "string" && typeof value.strategy === "string" &&
    value.paper_evaluation_eligible === false && isSegment(value.in_sample) && isSegment(value.out_of_sample) &&
    typeof value.data_source === "string" && typeof value.retrieved_at === "string" &&
    isRecord(value.parameters) && ["lookback", "threshold", "initial_cash", "fee_rate", "spread_rate", "slippage_rate"]
      .every((key) => typeof (value.parameters as Record<string, unknown>)[key] === "number") &&
    Array.isArray(value.walk_forward) && value.walk_forward.every((fold: unknown) =>
      isRecord(fold) && isSegment(fold.training) && isSegment(fold.test)) &&
    Array.isArray(value.limitations) && value.limitations.every((item: unknown) => typeof item === "string");
}

function isWeeklyScan(value: unknown): value is WeeklyScan {
  const finite = (item: unknown) => typeof item === "number" && Number.isFinite(item);
  return isRecord(value) && (value.status === "completed" || value.status === "partial") &&
    typeof value.retrieved_at === "string" &&
    (value.btc_four_week_return === null || finite(value.btc_four_week_return)) &&
    isRecord(value.errors) && Object.values(value.errors).every((item) => typeof item === "string") &&
    Array.isArray(value.limitations) && value.limitations.every((item: unknown) => typeof item === "string") &&
    Array.isArray(value.rankings) && value.rankings.every((item: unknown) =>
      isRecord(item) && typeof item.pair === "string" && typeof item.observed_at === "string" &&
      finite(item.one_week_return) && finite(item.four_week_return) && finite(item.daily_volatility));
}

function isOptimization(value: unknown): value is OptimizationReport {
  if (!isRecord(value) || !isRecord(value.request) || !isParameters(value.request.template) ||
    !Array.isArray(value.request.lookbacks) || !Array.isArray(value.request.thresholds)) return false;
  return value.request.lookbacks.every((item: unknown) => typeof item === "number" && Number.isFinite(item)) &&
    value.request.thresholds.every((item: unknown) => typeof item === "number" && Number.isFinite(item)) &&
    typeof value.retrieved_at === "string" && typeof value.data_source === "string" &&
    value.paper_evaluation_eligible === false && Array.isArray(value.limitations) &&
    value.limitations.every((item: unknown) => typeof item === "string") &&
    Array.isArray(value.folds) && value.folds.length > 0 && value.folds.every((item: unknown) =>
      isRecord(item) && typeof item.selected_lookback === "number" && Number.isFinite(item.selected_lookback) &&
      typeof item.selected_threshold === "number" && Number.isFinite(item.selected_threshold) &&
      isSegment(item.training) && isSegment(item.test));
}

function number(value: number | null, percent = false): string {
  if (value === null) return "Undefined";
  return `${(value * (percent ? 100 : 1)).toLocaleString(undefined, { maximumFractionDigits: 2 })}${percent ? "%" : ""}`;
}

function parametersFromForm(form: HTMLFormElement): Parameters {
  const data = new FormData(form);
  const text = (name: string) => String(data.get(name) ?? "");
  return {
    pair: text("pair"), strategy: text("strategy"), lookback: Number(text("lookback")),
    threshold: Number(text("threshold")), initial_cash: Number(text("initial_cash")),
    fee_rate: Number(text("fee_rate")), spread_rate: Number(text("spread_rate")),
    slippage_rate: Number(text("slippage_rate")),
  };
}

function Results({ label, result }: { label: string; result: Segment }) {
  const allValues = result.equity_curve.flatMap((point) => [point.value, point.benchmark]);
  const min = Math.min(...allValues);
  const max = Math.max(...allValues);
  const points = (key: "value" | "benchmark") => result.equity_curve.map((point, index) => {
    const x = index / Math.max(1, result.equity_curve.length - 1) * 100;
    const y = 95 - ((point[key] - min) / (max - min || 1)) * 90;
    return `${x},${y}`;
  }).join(" ");
  return <div className="research-result">
    <strong>{label} · {result.start.slice(0, 10)} to {result.end.slice(0, 10)} UTC</strong>
    <p>Strategy return: {number(result.total_return, true)} · Buy-and-hold: {number(result.benchmark_return, true)}
      {" · "}Maximum drawdown: {number(result.max_drawdown, true)}</p>
    <p>Closed trades: {result.completed_trades} · Win rate: {number(result.win_rate, true)}
      {" · "}Profit factor: {number(result.profit_factor)} · Fees: {number(result.fees_paid)}</p>
    <svg role="img" aria-label={`${label} equity: strategy in purple, benchmark in blue`}
      viewBox="0 0 100 100" preserveAspectRatio="none" style={{ width: "100%", height: "160px" }}>
      <polyline points={points("value")} fill="none" stroke="#71619d" strokeWidth="0.8" />
      <polyline points={points("benchmark")} fill="none" stroke="#587b99" strokeWidth="0.8" />
    </svg>
    <p>Strategy: purple · Buy-and-hold: blue. Each chart is independently scaled from {number(min)} to {number(max)}.
      Exact daily values are available below.</p>
    <details><summary>Daily equity and benchmark values</summary>
      <div style={{ overflowX: "auto", maxHeight: "24rem" }}>
        <table><thead><tr><th>Date (UTC)</th><th>Strategy</th><th>Buy-and-hold</th></tr></thead>
          <tbody>{result.equity_curve.map((point) => <tr key={point.timestamp}>
            <td>{point.timestamp.slice(0, 10)}</td><td>{number(point.value)}</td><td>{number(point.benchmark)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </div>;
}

export function StrategyLab() {
  const formRef = useRef<HTMLFormElement>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [scan, setScan] = useState<WeeklyScan | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [draftId, setDraftId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [registryError, setRegistryError] = useState<string | null>(null);
  const [registryMessage, setRegistryMessage] = useState<string | null>(null);
  const [registryBusy, setRegistryBusy] = useState(false);
  const [lookbackGrid, setLookbackGrid] = useState("");
  const [thresholdGrid, setThresholdGrid] = useState("");
  const [optimized, setOptimized] = useState<OptimizationReport | null>(null);
  const [optimizationError, setOptimizationError] = useState<string | null>(null);
  const [optimizing, setOptimizing] = useState(false);

  async function optimize() {
    setOptimizationError(null);
    setOptimized(null);
    if (!formRef.current || !formRef.current.reportValidity()) return;
    const parse = (input: string) => {
      const parts = input.split(",").map((part) => part.trim());
      if (parts.some((part) => !part)) return null;
      const values = parts.map(Number);
      return values.length <= 3 && values.every(Number.isFinite) && new Set(values).size === values.length ? values : null;
    };
    const lookbacks = parse(lookbackGrid);
    const thresholds = parse(thresholdGrid);
    if (!lookbacks || !thresholds || lookbacks.some((item) => !Number.isInteger(item) || item < 3 || item > 60) ||
      thresholds.some((item) => item <= 0 || item > 0.5)) {
      setOptimizationError("Enter 1–3 distinct lookbacks from 3 to 60 and thresholds above 0 to 0.5.");
      return;
    }
    const input = { template: parametersFromForm(formRef.current), lookbacks, thresholds };
    setOptimizing(true);
    try {
      const response = await fetch("/api/strategies/walk-forward", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
      });
      const data: unknown = await response.json();
      if (response.ok && isOptimization(data)) setOptimized(data);
      else setOptimizationError(isRecord(data) && typeof data.error === "string" ? data.error : "Walk-forward research failed.");
    } catch {
      setOptimizationError("Walk-forward research could not be reached.");
    } finally {
      setOptimizing(false);
    }
  }

  async function loadDrafts() {
    setRegistryError(null);
    try {
      const response = await fetch("/api/strategies/registry", { cache: "no-store" });
      const data: unknown = await response.json();
      if (response.ok && Array.isArray(data) && data.every(isDraft)) {
        setDrafts(data);
      } else {
        setDrafts(null);
        setRegistryError(isRecord(data) && typeof data.error === "string" ? data.error : "Strategy registry is unavailable.");
      }
    } catch {
      setDrafts(null);
      setRegistryError("Strategy registry is unavailable.");
    }
  }

  async function saveDraft() {
    setRegistryError(null);
    setRegistryMessage(null);
    if (!formRef.current || !formRef.current.reportValidity()) return;
    if (!hypothesis.trim() || (!draftId && !draftName.trim())) {
      setRegistryError("Enter a hypothesis and, for a new draft, a name.");
      return;
    }
    const data = {
      hypothesis: hypothesis.trim(), parameters: parametersFromForm(formRef.current),
      ...(!draftId ? { name: draftName.trim() } : {}),
    };
    setRegistryBusy(true);
    try {
      const response = await fetch("/api/strategies/registry", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ strategy_id: draftId, data }),
      });
      const result: unknown = await response.json();
      if (!response.ok) {
        const detail = isRecord(result) && typeof result.error === "string" ? result.error : "Could not save draft.";
        setRegistryError(response.status >= 500 ? `${detail} Refresh drafts before retrying; the save outcome may be unknown.` : detail);
      } else if ((draftId && isVersion(result)) || (!draftId && isDraft(result))) {
        if (!draftId && isDraft(result)) setDraftId(result.id);
        setRegistryMessage("Draft version saved. It is not activated or approved.");
        await loadDrafts();
      } else {
        setRegistryError("Unexpected response; refresh drafts before retrying.");
      }
    } catch {
      setRegistryError("The save outcome is unknown; refresh drafts before retrying.");
    } finally {
      setRegistryBusy(false);
    }
  }

  function loadVersion(draft: Draft, version: StrategyVersion) {
    if (!formRef.current) return;
    for (const [name, value] of Object.entries(version.parameters)) {
      const element = formRef.current.elements.namedItem(name);
      if (element instanceof HTMLInputElement || element instanceof HTMLSelectElement) element.value = String(value);
    }
    setDraftId(draft.id);
    setDraftName(draft.name);
    setHypothesis(version.hypothesis);
    setRegistryMessage(`Loaded ${draft.name}, version ${version.version}. Saving creates a new version.`);
    setReport(null);
  }

  async function runScan() {
    setScanning(true);
    setScan(null);
    setScanError(null);
    try {
      const response = await fetch("/api/strategies/weekly-scan", { cache: "no-store" });
      const result: unknown = await response.json();
      if (response.ok && isWeeklyScan(result)) setScan(result);
      else setScanError(isRecord(result) && typeof result.error === "string" ? result.error : "Weekly data is unavailable.");
    } catch {
      setScanError("Weekly data is unavailable.");
    } finally {
      setScanning(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setReport(null);
    setError(null);
    const input = parametersFromForm(event.currentTarget);
    setLoading(true);
    try {
      const response = await fetch("/api/strategies/backtest", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
      });
      const result: unknown = await response.json();
      if (!response.ok) {
        setError(isRecord(result) && typeof result.error === "string" ? result.error : "Backtest failed.");
      } else if (isReport(result)) {
        setReport(result);
      } else {
        setError("The backtest service returned an unexpected response.");
      }
    } catch {
      setError("The backtest service could not be reached.");
    } finally {
      setLoading(false);
    }
  }

  return <section className="surface-card research-panel workspace-panel strategy-workspace">
    <span className="eyebrow">STRATEGY LAB · EXPERIMENTAL</span>
    <h1>Spot strategy research</h1>
    <p>Backtest simple daily spot rules against CoinDCX candles. This is not an options backtest,
      proposal, recommendation, or paper-trading approval. Results are not saved.</p>
    <div className="research-result">
      <h2>Weekly return ranking</h2>
      <p>On demand: compares only BTC and ETH. It does not assess liquidity, news or options.</p>
      <button type="button" onClick={runScan} disabled={scanning}>{scanning ? "Scanning…" : "Scan recent returns"}</button>
      {scanError && <p className="research-error" role="alert">{scanError}</p>}
      {scan && <div aria-live="polite">
        <p>{scan.status === "partial" ? "Partial results" : "Both markets returned"} · Retrieved {scan.retrieved_at}</p>
        {Object.entries(scan.errors).map(([pair, reason]) => <p className="research-error" key={pair}>{pair}: {reason}</p>)}
        <ol>{scan.rankings.map((item) => <li key={item.pair}>{item.pair} · 1 week {number(item.one_week_return, true)}
          {" · "}4 weeks {number(item.four_week_return, true)} · Daily return volatility {number(item.daily_volatility, true)}
          {" · "}Closed at {item.observed_at}</li>)}</ol>
        <p>BTC four-week return: {scan.btc_four_week_return === null ? "Unavailable" : number(scan.btc_four_week_return, true)}</p>
        {scan.limitations.map((item) => <p className="research-limitation" key={item}>{item}</p>)}
      </div>}
    </div>
    <form className="options-form" onSubmit={submit} ref={formRef}>
      <label>Instrument<select name="pair" required defaultValue="B-BTC_USDT">
        <option value="B-BTC_USDT">BTC / USDT</option><option value="B-ETH_USDT">ETH / USDT</option>
      </select></label>
      <label>Research rule<select name="strategy" required defaultValue="mean_reversion">
        <option value="mean_reversion">Mean reversion</option><option value="momentum">Momentum</option>
        <option value="volatility">Low-volatility trend</option>
      </select></label>
      <label>Lookback (days)<input name="lookback" type="number" min="3" max="100" step="1" required /></label>
      <label>Threshold (decimal)<input name="threshold" type="number" min="0.000001" max="0.5" step="any" required /></label>
      <label>Initial cash (USDT)<input name="initial_cash" type="number" min="0.01" max="1000000000" step="any" required /></label>
      <label>Fee per trade (decimal)<input name="fee_rate" type="number" min="0" max="0.05" step="any" required /></label>
      <label>Full spread (decimal)<input name="spread_rate" type="number" min="0" max="0.05" step="any" required /></label>
      <label>Slippage per trade (decimal)<input name="slippage_rate" type="number" min="0" max="0.05" step="any" required /></label>
      <div className="research-controls"><button type="submit" disabled={loading || optimizing}>{loading ? "Running…" : "Run backtest"}</button></div>
    </form>
    <p>For mean reversion and momentum, threshold is distance from the rolling mean. For low-volatility trend,
      it is the standard deviation of daily returns. Enter rates as decimals: 0.001 means 0.1%.
      The first run may take several minutes while the simulation engine initializes.</p>
    <div className="research-result">
      <h2>Walk-forward parameter research</h2>
      <p>Uses the instrument, rule and cost assumptions above. Enter up to three comma-separated candidates
        per field; these replace the template lookback and threshold. Each 90-day training window selects the
        best net return before testing the next 30 days. Repeated experimentation can overfit.</p>
      <div className="options-form">
        <label>Candidate lookbacks (3–60 days)<input value={lookbackGrid}
          onChange={(event) => setLookbackGrid(event.target.value)} placeholder="e.g. 10,20" /></label>
        <label>Candidate thresholds (decimal)<input value={thresholdGrid}
          onChange={(event) => setThresholdGrid(event.target.value)} placeholder="e.g. 0.01,0.02" /></label>
      </div>
      <button type="button" disabled={loading || optimizing} onClick={() => void optimize()}>
        {optimizing ? "Running…" : "Run walk-forward research"}
      </button>
      {optimizationError && <p className="research-error" role="alert">{optimizationError}</p>}
      {optimized && <div aria-live="polite">
        <p>{optimized.data_source} · {optimized.request.template.pair} · {optimized.request.template.strategy}
          {" · "}Retrieved {optimized.retrieved_at}</p>
        <p>Lookbacks: {optimized.request.lookbacks.join(", ")} · Thresholds: {optimized.request.thresholds.join(", ")}
          {" · "}Initial cash {optimized.request.template.initial_cash} USDT · Fee {optimized.request.template.fee_rate}
          {" · "}Spread {optimized.request.template.spread_rate} · Slippage {optimized.request.template.slippage_rate}</p>
        {optimized.folds.map((fold, index) => <details key={fold.test.start}>
          <summary>Fold {index + 1} · selected {fold.selected_lookback} days / {fold.selected_threshold}
            {" · "}test from {fold.test.start.slice(0, 10)} UTC</summary>
          <Results label="Training" result={fold.training} />
          <Results label="Following test" result={fold.test} />
        </details>)}
        {optimized.limitations.map((item) => <p className="research-limitation" key={item}>{item}</p>)}
        <p>Not eligible for paper evaluation.</p>
      </div>}
    </div>
    <div className="research-result">
      <h2>Strategy drafts</h2>
      <p>Save the form parameters with a hypothesis. Versions are immutable drafts; no strategy is activated.
        Shows the latest 50 drafts, with up to 100 versions each.</p>
      <div className="options-form">
        <label>Draft name<input maxLength={100} value={draftName} disabled={draftId !== null}
          onChange={(event) => setDraftName(event.target.value)} /></label>
        <label>Hypothesis<textarea maxLength={2000} value={hypothesis}
          onChange={(event) => setHypothesis(event.target.value)} /></label>
      </div>
      <div className="research-controls">
        <button type="button" onClick={() => void saveDraft()} disabled={registryBusy}>
          {registryBusy ? "Saving…" : draftId ? "Save new version" : "Save new draft"}
        </button>
        <button type="button" disabled={registryBusy} onClick={() => { setDraftId(null); setDraftName(""); setHypothesis(""); setRegistryMessage(null); }}>
          Start new draft
        </button>
        <button type="button" disabled={registryBusy} onClick={() => void loadDrafts()}>Refresh drafts</button>
      </div>
      {registryError && <p className="research-error" role="alert">{registryError}</p>}
      {registryMessage && <p aria-live="polite">{registryMessage}</p>}
      {drafts?.length === 0 && <p>No saved drafts.</p>}
      {drafts?.map((draft) => <div key={draft.id}>
        <strong>{draft.name} · Draft</strong>
        <ul>{draft.versions.map((version) => <li key={version.id}>
          <button type="button" disabled={registryBusy} onClick={() => loadVersion(draft, version)}>Load version {version.version}</button>
          {" · "}{version.hypothesis}
        </li>)}</ul>
      </div>)}
    </div>
    {error && <p className="research-error" role="alert">{error}</p>}
    {report && <div aria-live="polite">
      <h2>{report.pair} · {report.strategy.replaceAll("_", " ")} · research only</h2>
      <p>{report.data_source} · Retrieved {report.retrieved_at} · Lookback {report.parameters.lookback} days
        {" · "}Threshold {report.parameters.threshold} · Initial cash {report.parameters.initial_cash} USDT</p>
      <p>Per-trade fee {report.parameters.fee_rate} · Full spread {report.parameters.spread_rate}
        {" · "}Per-trade slippage {report.parameters.slippage_rate}</p>
      <Results label="In-sample" result={report.in_sample} />
      <Results label="Out-of-sample" result={report.out_of_sample} />
      <h3>Rolling forward tests</h3>
      <p>Each fold uses 90 training days and the following 30 test days. Parameters are fixed, not optimized.</p>
      {report.walk_forward.length === 0 && <p>Not enough daily candles for a complete fold.</p>}
      {report.walk_forward.map((fold, index) => <details key={fold.test.start}>
        <summary>Fold {index + 1} · test from {fold.test.start.slice(0, 10)} UTC</summary>
        <Results label="Training" result={fold.training} />
        <Results label="Following test" result={fold.test} />
      </details>)}
      {report.limitations.map((item) => <p className="research-limitation" key={item}>{item}</p>)}
      <p>Not eligible for paper evaluation.</p>
    </div>}
  </section>;
}
