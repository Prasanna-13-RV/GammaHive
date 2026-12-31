import { PageHeader } from "@/components/page-header";
import { RunPlanner } from "@/components/run-planner";

export default async function NewRunPage({ searchParams }: { searchParams: Promise<{ coin?: string; mode?: string }> }) {
  const params = await searchParams;
  const coin = params.coin && /^[A-Z0-9]{2,12}$/.test(params.coin) ? params.coin : "";
  const mode = params.mode === "live_assist" ? "live_assist" : "paper";
  return (
    <div className="page-stack">
      <PageHeader eyebrow="NEW RUN · PAPER OR REAL" title="What should the team" accent="aim for?">
        Pick paper money or your real account, the currency, and optionally a money goal. With no goal, the team follows the market trend.
      </PageHeader>
      <RunPlanner initialCoin={coin} initialMode={mode} />
    </div>
  );
}
