import { PageHeader } from "@/components/page-header";
import { StrategyLab } from "@/components/strategy-lab";

export default function StrategiesPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="STRATEGY LAB" title="Test ideas on" accent="history">Backtest and walk-forward the team&apos;s strategies on CoinDCX data.</PageHeader>
      <div className="workspace-steps"><span><b>01</b> Pick a market</span><span><b>02</b> Test historical rules</span><span><b>03</b> Save a draft</span><small>Research only · no orders</small></div>
      <StrategyLab />
    </div>
  );
}
