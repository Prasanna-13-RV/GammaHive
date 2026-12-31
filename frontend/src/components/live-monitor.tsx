"use client";

import { useTelemetry } from "@/components/telemetry-context";

export function LiveMonitor() {
  const { snap, error } = useTelemetry();
  const usage = snap?.saved_usage;
  return <div className="monitor">
    {error && <p className="research-error" role="alert">{error}</p>}
    <section className="surface-card">
      <span className="eyebrow">YOUR RUN USAGE</span>
      <h2>AI usage across your runs</h2>
      {usage ? <div className="paper-kpis">
        <div><small>Runs</small><strong>{usage.runs}</strong></div>
        <div><small>AI calls</small><strong>{usage.calls}</strong></div>
        <div><small>Tokens in / out</small><strong>{usage.input_tokens.toLocaleString()} / {usage.output_tokens.toLocaleString()}</strong></div>
        <div><small>Reported cost</small><strong>${usage.cost_usd.toFixed(2)}</strong></div>
      </div> : <p>Run usage is unavailable.</p>}
      <p className="options-foot">Gemini charges are not included. Server-wide request and AI activity is not shown to users, to protect account privacy. Usage outside trading runs is not included.</p>
    </section>
  </div>;
}
