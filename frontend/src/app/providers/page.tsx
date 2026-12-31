import { PageHeader } from "@/components/page-header";
import { ProviderStatus } from "@/components/provider-status";
import Link from "next/link";
import { AgentModels } from "@/components/agent-models";

export default function ProvidersPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="AI PROVIDERS" title="Provider" accent="connections">
        Connect your tools and see exactly where AI is used.
      </PageHeader>
      <section className="surface-card provider-intro">
        <div><span className="eyebrow">YOUR AI CONTROL ROOM</span>
        <h2>Connect your intelligence.</h2>
        <p>Choose the models behind your team. The research office visualizes a rule-based pipeline; AI is used only when explicitly selected for agents or review.</p>
        <Link href="/agents" className="office-ghost">Explore Agent files →</Link></div>
        <div className="provider-intro-aside"><span>01</span><strong>Connect a provider</strong><small>Check availability and discover models.</small>
          <span>02</span><strong>Choose your team</strong><small>Assign a provider and model to each AI agent.</small></div>
      </section>
      <section className="provider-grid" aria-label="Provider connections">
        <ProviderStatus provider="claude" />
        <ProviderStatus provider="copilot" />
        <ProviderStatus provider="ollama" />
        <ProviderStatus provider="gemini" />
      </section>
      <AgentModels />
    </div>
  );
}
