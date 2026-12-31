"use client";

type Metrics = { total_return_pct: number; max_drawdown_pct: number; worst_fold_pct: number; median_fold_pct: number; worst_30d_pct: number; trades: number; liquidated: boolean };
export type Ranked = { name: string; family: string; leverage: number; score: number; rating: "robust" | "mixed" | "fragile" | "fails"; normal: Metrics; stressed: Metrics; signal_today: "long" | "short" | "flat" };
export type Quant = {
  status: "ready" | "unavailable"; summary: string; bars: number; tested: number; consensus: Record<string, number>;
  top: Ranked[]; worst: Ranked[]; benchmark_return_pct: number | null; hedge_cost_pct: number; assumptions: string[];
};
const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(0)}%`;

function Rows({ items }: { items: Ranked[] }) {
  return (
    <tbody>{items.map((s) => (
      <tr key={`${s.name}-${s.leverage}`}>
        <td>{s.name}<small>{s.family}</small></td>
        <td>{s.leverage}x</td>
        <td><span className={`rate rate-${s.rating}`}>{s.rating}</span></td>
        <td className={s.normal.total_return_pct >= 0 ? "pos" : "neg"}>{pct(s.normal.total_return_pct)}</td>
        <td className={s.normal.worst_fold_pct >= 0 ? "pos" : "neg"}>{pct(s.normal.worst_fold_pct)}</td>
        <td>−{s.normal.max_drawdown_pct.toFixed(0)}%</td>
        <td className={s.stressed.total_return_pct >= 0 ? "pos" : "neg"}>{s.stressed.liquidated ? "liquidated" : pct(s.stressed.total_return_pct)}</td>
        <td><span className={`sig sig-${s.signal_today}`}>{s.signal_today}</span></td>
      </tr>
    ))}</tbody>
  );
}

export function QuantCard({ q }: { q: Quant }) {
  return (
    <article className="surface-card quant-card" aria-label="Strategy tournament">
      <div className="card-heading">
        <div><span className="eyebrow">STRATEGY TOURNAMENT · {q.tested} TESTED</span><h2>Which strategies survive the worst case?</h2></div>
        <span className="quiet-badge">Historical simulation</span>
      </div>
      <p className="options-summary">{q.summary}</p>
      {q.status === "ready" && (
        <>
          <div className="options-table-wrap">
            <table className="options-table">
              <thead><tr><th>Strategy</th><th>Lev.</th><th>Rating</th><th>Total return</th><th>Worst period*</th><th>Max drop</th><th>Costs ×3</th><th>Says today</th></tr></thead>
              <Rows items={q.top} />
            </table>
          </div>
          <p className="options-foot">* History is cut into 4 periods; this is the worst one. &ldquo;Costs ×3&rdquo; re-runs it with fees and slippage tripled.
            Buy-and-hold over the same data: {q.benchmark_return_pct === null ? "n/a" : pct(q.benchmark_return_pct)}.</p>
          <div className="quant-hedge">
            <b>About the &ldquo;short INR futures + long USDT futures&rdquo; idea:</b> on CoinDCX both are the <em>same contract</em> (e.g. B-BTC_USDT),
            only the margin currency differs. Opposite positions cancel exactly, so there is no profit in any trend, only the fees and slippage on four orders
            (about <b>{q.hedge_cost_pct}%</b> of position size just to open and close). It is a guaranteed small loss, not an edge.
          </div>
          <details className="verdict-details"><summary>Strategies that failed worst</summary>
            <div className="options-table-wrap"><table className="options-table"><tbody>
              {q.worst.map((s) => <tr key={`${s.name}-${s.leverage}`}><td>{s.name}</td><td>{s.leverage}x</td>
                <td><span className={`rate rate-${s.rating}`}>{s.rating}</span></td>
                <td>{s.normal.liquidated ? "liquidated in the test" : `worst period ${pct(s.normal.worst_fold_pct)}`}</td></tr>)}
            </tbody></table></div>
          </details>
        </>
      )}
      <details className="verdict-details"><summary>Assumptions and limits</summary><ul className="plan-notes">{q.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></details>
    </article>
  );
}
