"use client";

import Link from "next/link";

type NewsArticle = {
  title: string; url: string; published_at: string; relevance: string;
  source: string; sentiment: number | null;
};
export type Message = {
  message_id: string;
  sender_agent: string;
  timestamp: string;
  message_type: string;
  status: string;
  interval?: string;
  payload: Record<string, unknown>;
  evidence: Array<Record<string, unknown>>;
};
export type DialogueLine = { from_agent: string; to_agent: string; text: string; timestamp: string };
export type ResearchRun = {
  conversation_id: string;
  status: string;
  instrument: string;
  timestamp: string;
  messages: Message[];
  errors: Record<string, string>;
  limitations: string[];
  dialogue?: DialogueLine[];
  budget?: number | null;
};

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNewsArticle(value: unknown): value is NewsArticle {
  if (!isRecord(value) || typeof value.title !== "string" || typeof value.url !== "string" ||
    typeof value.published_at !== "string" || typeof value.relevance !== "string" ||
    typeof value.source !== "string" || (value.sentiment !== null && typeof value.sentiment !== "number")) return false;
  try {
    const url = new URL(value.url);
    return url.protocol === "https:" &&
      (url.hostname === "cointelegraph.com" || url.hostname === "www.federalreserve.gov");
  } catch {
    return false;
  }
}

function displayNumber(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(value)
    : "Unavailable";
}

function isHypothesis(value: unknown): value is Record<string, unknown> {
  return isRecord(value) && [
    "name", "category", "observed_regime", "underlying", "entry_rule", "exit_rule",
    "stop_loss", "position_sizing", "options_requirements", "maximum_risk", "backtest_status", "rationale",
  ].every((key) => typeof value[key] === "string") &&
    Array.isArray(value.limitations) && value.limitations.every((item: unknown) => typeof item === "string");
}

export function EvidenceDetails({ run }: { run: ResearchRun }) {
  const regime = run.messages.find((message) => message.sender_agent === "regime");
  const technical = run.messages.filter((message) => message.sender_agent === "technical");
  const news = run.messages.find((message) => message.sender_agent === "news");
  const critic = run.messages.find((message) => message.sender_agent === "critic");
  const strategy = run.messages.find((message) => message.sender_agent === "strategy");
  const portfolio = run.messages.find((message) => message.sender_agent === "portfolio");
  const options = run.messages.find((message) => message.sender_agent === "options_specialist");
  const articles = news?.evidence.filter(isNewsArticle) ?? [];

  return (
    <section className="surface-card research-panel" aria-label="Detailed evidence">
      <div className="card-heading"><div><span className="eyebrow">UNDER THE HOOD</span><h2>Detailed evidence</h2></div></div>
      <div className="research-results">
          <strong>{run.instrument} · {run.status === "partial" ? "Partial results" : "Analysis complete"} · {new Date(run.timestamp).toLocaleString()}</strong>
          {Object.entries(run.errors).map(([name, message]) => (
            <p className="research-error" key={name}>{name}: {message}</p>
          ))}
          {regime && (
            <div className="research-result">
              <strong>Market regime: {String(regime.payload.regime ?? "Unavailable").replaceAll("_", " ")}</strong>
              <p>Message ID: {regime.message_id}</p>
              <p>Timeframe directions: {isRecord(regime.payload.timeframe_directions)
                ? Object.entries(regime.payload.timeframe_directions).map(([key, value]) => `${key}: ${String(value)}`).join(", ")
                : "Unavailable"}</p>
            </div>
          )}
          {technical.map((message) => (
            <div className="research-result" key={message.interval}>
              <strong>Technical · {message.interval}</strong>
              <p>Message ID: {message.message_id}</p>
              <p>Close {displayNumber(message.payload.last_close)} · SMA 20 {displayNumber(message.payload.sma_20)} · EMA 20 {displayNumber(message.payload.ema_20)} · RSI 14 {displayNumber(message.payload.rsi_14)} · ATR 14 {displayNumber(message.payload.atr_14)}</p>
              <p>MACD {displayNumber(message.payload.macd)} · Support {displayNumber(message.payload.support_20)} · Resistance {displayNumber(message.payload.resistance_20)}</p>
              <p>UTC session VWAP proxy {displayNumber(message.payload.vwap_utc_session_proxy)} · Volume ratio {displayNumber(message.payload.volume_ratio_20)}</p>
              <p>Latest candle opened: {typeof message.evidence[0]?.observed_at === "string"
                ? new Date(message.evidence[0].observed_at).toLocaleString()
                : "Unavailable"}</p>
            </div>
          ))}
          {news && (
            <div className="research-result">
              <strong>Recent headlines · Cointelegraph and Federal Reserve</strong>
              <p>Message ID: {news.message_id}</p>
              <p>Keyword relevance and headline tone are rough heuristics, not verified market sentiment. Event times are not assessed.</p>
              {articles.length === 0 && <p>No recent valid headlines returned by this feed.</p>}
              <ul>{articles.map((article) => (
                <li key={article.url}><a href={article.url} target="_blank" rel="noopener noreferrer">{article.title}</a>
                  {" · "}{article.source} · {new Date(article.published_at).toLocaleString()} · {article.relevance.replaceAll("_", " ")}
                  {" · "}keyword tone: {article.sentiment === null ? "unassessed" : article.sentiment > 0 ? "positive" : "negative"}</li>
              ))}</ul>
            </div>
          )}
          {strategy && (
            <div className="research-result">
              <strong>Strategy agent · fixed research templates</strong>
              <p>These are not novel discoveries, trade recommendations or tested strategies.
                Use <Link href="/strategies">Strategy Lab</Link> to investigate them.</p>
              {Array.isArray(strategy.payload.hypotheses) &&
                strategy.payload.hypotheses.filter(isHypothesis).map((item) => <div key={String(item.category)}>
                  <strong>{String(item.name)} · {String(item.backtest_status).replaceAll("_", " ")}</strong>
                  <p>Observed regime: {String(item.observed_regime).replaceAll("_", " ")}. {String(item.rationale)}</p>
                  <p>Entry: {String(item.entry_rule)} Exit: {String(item.exit_rule)}</p>
                  <p>{String(item.stop_loss)} {String(item.position_sizing)}</p>
                  <p>{String(item.options_requirements)} {String(item.maximum_risk)}</p>
                </div>)}
              {Array.isArray(strategy.payload.limitations) && strategy.payload.limitations
                .filter((item): item is string => typeof item === "string")
                .map((item) => <p className="research-limitation" key={item}>{item}</p>)}
              <p>Source message IDs: {Array.isArray(strategy.payload.source_message_ids)
                ? strategy.payload.source_message_ids.filter((item): item is string => typeof item === "string").join(", ") || "Unavailable"
                : "Unavailable"}</p>
            </div>
          )}
          {portfolio && (
            <div className="research-result">
              <strong>Portfolio agent · user-reported activity</strong>
              <p>Message ID: {portfolio.message_id} · Records: {String(portfolio.payload.record_count ?? "Unavailable")}</p>
              <p>Activity is unverified and may be incomplete or duplicated. It is not a reconciled position,
                exposure, balance or P&amp;L.</p>
              {Array.isArray(portfolio.payload.reported_flows) && portfolio.payload.reported_flows.length > 0 &&
                <details><summary>Reported contract activity</summary><ul>
                  {portfolio.payload.reported_flows.filter(isRecord).map((flow, index) => <li key={index}>
                    {String(flow.instrument)} · net reported quantity {String(flow.net_reported_quantity)}
                    {" · "}records {String(flow.record_count)}
                  </li>)}
                </ul></details>}
              {Array.isArray(portfolio.payload.limitations) && portfolio.payload.limitations
                .filter((item): item is string => typeof item === "string")
                .map((item) => <p className="research-limitation" key={item}>{item}</p>)}
            </div>
          )}
          {options && (
            <div className="research-result">
              <strong>Options specialist · manual theoretical analysis</strong>
              <p>Message ID: {options.message_id} · Inputs and contract terms are user-supplied and unverified.
                {" · "}Observed: {typeof options.evidence[0]?.observed_at === "string"
                  ? options.evidence[0].observed_at : "Unavailable"}</p>
              {isRecord(options.payload.analytics) && <>
                {isRecord(options.payload.analytics.input) && <p>Contract: {String(options.payload.analytics.input.instrument)}</p>}
                <p>Per-unit value: {displayNumber(options.payload.analytics.theoretical_price_per_unit)}
                  {" · "}Delta: {displayNumber(options.payload.analytics.delta_per_unit)}</p>
                {options.payload.analytics.stale === true && <p className="research-error">The input snapshot is stale.</p>}
              </>}
              {Array.isArray(options.payload.findings) && options.payload.findings
                .filter((item): item is string => typeof item === "string")
                .map((item) => <p className="research-limitation" key={item}>{item}</p>)}
            </div>
          )}
          {critic && (
            <div className="research-result">
              <strong>Critic · deterministic research checks</strong>
              <p>These checks challenge the research; they are not a risk assessment or approval.</p>
              {Array.isArray(critic.payload.findings) && <ul>
                {critic.payload.findings.filter((item): item is string => typeof item === "string")
                  .map((item) => <li key={item}>{item}</li>)}
              </ul>}
              <p>Reviewed message IDs: {Array.isArray(critic.payload.reviewed_message_ids)
                ? critic.payload.reviewed_message_ids.filter((item): item is string => typeof item === "string").join(", ")
                : "Unavailable"}</p>
            </div>
          )}
          <details className="research-result">
            <summary>Agent activity and evidence references</summary>
            <p>This records generated messages and critique, not an interactive agent debate or consensus.</p>
            <ol>{run.messages.map((message) => <li key={message.message_id}>
              {message.sender_agent} · {message.message_type.replaceAll("_", " ")} · {message.status}
              {" · "}{message.timestamp} · ID {message.message_id}
            </li>)}</ol>
          </details>
          {run.limitations.map((limitation) => <p className="research-limitation" key={limitation}>{limitation}</p>)}
        </div>
    </section>
  );
}
