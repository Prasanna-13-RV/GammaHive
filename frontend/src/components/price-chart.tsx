"use client";

export type ChartPoint = { t: number; o: number; h: number; l: number; c: number; ema20: number | null; sma50: number | null };
export type ChartSeries = { interval: string; points: ChartPoint[]; support: number | null; resistance: number | null };

const TITLES: Record<string, string> = { "1h": "1 hour · entry timing", "1d": "1 day · trend", "1w": "1 week · big picture" };
const fmt = (v: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 1 ? 2 : Math.abs(v) >= 0.01 ? 4 : 8 }).format(v);

function Chart({ s }: { s: ChartSeries }) {
  const W = 640, H = 250, PL = 8, PR = 62, PT = 10, PB = 22;
  const pts = s.points;
  if (pts.length < 2) return <p className="pie-empty">Not enough candles to draw this chart.</p>;
  const levels = [s.support, s.resistance].filter((x): x is number => x !== null);
  const lo = Math.min(...pts.map((p) => p.l), ...levels), hi = Math.max(...pts.map((p) => p.h), ...levels);
  const pad = (hi - lo) * 0.05 || 1;
  const y = (v: number) => PT + (1 - (v - (lo - pad)) / (hi - lo + 2 * pad)) * (H - PT - PB);
  const step = (W - PL - PR) / pts.length;
  const x = (i: number) => PL + step * (i + 0.5);
  const line = (key: "ema20" | "sma50") => pts
    .map((p, i) => (p[key] === null ? null : `${x(i).toFixed(1)},${y(p[key] as number).toFixed(1)}`))
    .filter(Boolean).join(" ");
  const date = (t: number) => new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="price-chart" role="img"
      aria-label={`${s.interval} price chart from ${date(pts[0].t)} to ${date(pts[pts.length - 1].t)}, last close ${fmt(pts[pts.length - 1].c)}`}>
      {[0, 0.25, 0.5, 0.75, 1].map((f) => {
        const v = lo - pad + f * (hi - lo + 2 * pad);
        return <g key={f}><line x1={PL} x2={W - PR} y1={y(v)} y2={y(v)} className="chart-grid" />
          <text x={W - PR + 6} y={y(v) + 4} className="chart-axis">{fmt(v)}</text></g>;
      })}
      {s.resistance !== null && <><line x1={PL} x2={W - PR} y1={y(s.resistance)} y2={y(s.resistance)} className="chart-res" />
        <text x={PL + 4} y={y(s.resistance) - 3} className="chart-level">resistance {fmt(s.resistance)}</text></>}
      {s.support !== null && <><line x1={PL} x2={W - PR} y1={y(s.support)} y2={y(s.support)} className="chart-sup" />
        <text x={PL + 4} y={y(s.support) + 11} className="chart-level">support {fmt(s.support)}</text></>}
      {pts.map((p, i) => (
        <g key={p.t} className={p.c >= p.o ? "candle-up" : "candle-down"}>
          <line x1={x(i)} x2={x(i)} y1={y(p.h)} y2={y(p.l)} />
          <rect x={x(i) - Math.max(step * 0.32, 1)} width={Math.max(step * 0.64, 2)} y={Math.min(y(p.o), y(p.c))}
            height={Math.max(Math.abs(y(p.o) - y(p.c)), 1)} />
        </g>
      ))}
      <polyline points={line("ema20")} className="chart-ema" fill="none" />
      <polyline points={line("sma50")} className="chart-sma" fill="none" />
      <text x={PL} y={H - 5} className="chart-axis">{date(pts[0].t)}</text>
      <text x={W - PR} y={H - 5} textAnchor="end" className="chart-axis">{date(pts[pts.length - 1].t)}</text>
    </svg>
  );
}

export function PriceCharts({ series }: { series: ChartSeries[] }) {
  if (!series.length) return null;
  return (
    <article className="surface-card chart-card" aria-label="Price charts">
      <div className="card-heading"><div><span className="eyebrow">THE CHARTS THE TEAM READ</span><h2>Price across timeframes</h2></div></div>
      <div className="research-chart-grid">{series.map((s) => (
        <section key={s.interval} aria-label={`${s.interval} price chart`}>
          <h3>{TITLES[s.interval] ?? s.interval}</h3>
          <Chart s={s} />
        </section>
      ))}</div>
      <p className="chart-legend"><i className="lg-ema" /> 20-period average <i className="lg-sma" /> 50-period average
        <i className="lg-up" /> up candle <i className="lg-down" /> down candle</p>
      <p className="options-foot">Why three timeframes: the <b>weekly</b> chart shows the big-picture trend, the <b>daily</b> chart the
        current trend, and the <b>hourly</b> chart the timing of an entry. Calls that fight the weekly trend are riskier.</p>
    </article>
  );
}
