import { PageHeader } from "@/components/page-header";
import { AIOffice } from "@/components/ai-office";

export default async function ResearchPage({ searchParams }: { searchParams: Promise<{ coin?: string }> }) {
  const { coin } = await searchParams;
  const initialCoin = coin && /^[A-Z0-9]{2,12}$/.test(coin) ? coin : "BTC";
  return (
    <div className="page-stack">
      <PageHeader eyebrow="AI RESEARCH OFFICE" title="Ask the team for a" accent="second opinion">
        Explore charts and rule-based signals, then optionally request an AI review. Research only; no orders.
      </PageHeader>
      <AIOffice initialCoin={initialCoin} />
    </div>
  );
}
