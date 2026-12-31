import { PageHeader } from "@/components/page-header";
import { DraftProposals } from "@/components/draft-proposals";

export default function TradingPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="DRAFT PROPOSALS" title="Ideas waiting for" accent="you">Proposals drafted from research. You decide what happens next.</PageHeader>
      <div className="workspace-steps"><span><b>01</b> Set risk limits</span><span><b>02</b> Create a draft</span><span><b>03</b> Run checks</span><small>Drafts only · no orders</small></div>
      <DraftProposals />
    </div>
  );
}
