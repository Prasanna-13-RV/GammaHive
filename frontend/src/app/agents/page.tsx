import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { AgentFiles } from "@/components/agent-files";

export default function AgentFilesPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="AI TEAM" title="Agent" accent="files">
        The trading team&apos;s agents are Markdown files you can read, edit, export and import. Their AI provider is set up in <Link href="/providers">AI providers</Link>.
      </PageHeader>
      <AgentFiles />
    </div>
  );
}
