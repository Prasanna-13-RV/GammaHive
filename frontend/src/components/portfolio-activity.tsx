"use client";

import { useState } from "react";

type Flow = {
  exchange: string; instrument: string; underlying: string; option_type: string; strike: string;
  expiry: string; multiplier: string; quote_currency: string; net_reported_quantity: string;
  record_count: number; execution_ids: string[]; latest_execution_at: string;
};
type Activity = {
  status: "partial" | "unavailable"; assessed_at: string; record_count: number | null;
  reported_flows: Flow[]; truncated: boolean; limitations: string[];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isActivity(value: unknown): value is Activity {
  if (!isRecord(value) || (value.status !== "partial" && value.status !== "unavailable") ||
    typeof value.assessed_at !== "string" || (value.record_count !== null && typeof value.record_count !== "number") ||
    typeof value.truncated !== "boolean" || !Array.isArray(value.limitations) ||
    !value.limitations.every((item: unknown) => typeof item === "string") || !Array.isArray(value.reported_flows)) return false;
  return value.reported_flows.every((item: unknown) => isRecord(item) &&
    ["exchange", "instrument", "underlying", "option_type", "strike", "expiry", "multiplier",
      "quote_currency", "net_reported_quantity", "latest_execution_at"].every((key) => typeof item[key] === "string") &&
    typeof item.record_count === "number" && Array.isArray(item.execution_ids) && item.execution_ids.length > 0 &&
    item.execution_ids.every((id: unknown) => typeof id === "string"));
}

export function PortfolioActivity() {
  const [result, setResult] = useState<Activity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch("/api/portfolio-activity", { cache: "no-store" });
      const data: unknown = await response.json();
      if (response.ok && isActivity(data)) setResult(data);
      else setError(isRecord(data) && typeof data.error === "string" ? data.error : "Portfolio activity is unavailable.");
    } catch {
      setError("Portfolio activity is unavailable.");
    } finally {
      setLoading(false);
    }
  }

  return <section className="surface-card research-panel">
    <span className="eyebrow">PORTFOLIO AGENT · REPORTED ACTIVITY</span>
    <h2>Review manually reported fills</h2>
    <p>Net quantities summarize only your recorded buys minus sells. They are not verified positions,
      balances, exposure, or P&amp;L and must not be used as a risk approval.</p>
    <button type="button" className="office-ghost" disabled={loading} onClick={() => void load()}>{loading ? "Loading…" : "Load activity"}</button>
    {error && <p className="research-error" role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p>{result.status === "unavailable" ? "Summary unavailable" : `${result.record_count} reported records`} · {result.assessed_at}</p>
      {result.record_count === 0 && <p>No manually reported execution records.</p>}
      {result.reported_flows.map((flow) => <div className="research-result" key={flow.execution_ids[0]}>
        <strong>{flow.exchange} · {flow.instrument} · {flow.option_type}</strong>
        <p>Underlying {flow.underlying} · Strike {flow.strike} {flow.quote_currency} · Expiry {flow.expiry}
          {" · "}Multiplier {flow.multiplier}</p>
        <p>Net reported quantity: {flow.net_reported_quantity} · {flow.record_count} records
          {" · "}Last reported execution: {flow.latest_execution_at}</p>
        <details><summary>Source execution IDs</summary><p>{flow.execution_ids.join(", ")}</p></details>
      </div>)}
      {result.limitations.map((item) => <p className="research-limitation" key={item}>{item}</p>)}
    </div>}
  </section>;
}
