import { PageHeader } from "@/components/page-header";
import { RunsList } from "@/components/runs-list";

export default function RunsPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="PAPER AND REAL · SAVED HISTORY" title="Trading" accent="runs">
        Every run you start is saved with its own account and settings. New activity is temporary and disappears when the backend restarts.
      </PageHeader>
      <RunsList />
    </div>
  );
}
