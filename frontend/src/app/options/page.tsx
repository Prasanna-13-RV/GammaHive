import { PageHeader } from "@/components/page-header";
import { ManualExecutions } from "@/components/manual-executions";
import { PortfolioActivity } from "@/components/portfolio-activity";

export default function TradeJournalPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="TRADE JOURNAL" title="Your executed" accent="trades">Import trades you placed outside CoinDCX. CoinDCX trades are read automatically on Account review.</PageHeader>
      <ManualExecutions />
      <PortfolioActivity />
    </div>
  );
}
