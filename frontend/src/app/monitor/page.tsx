import { PageHeader } from "@/components/page-header";
import { LiveMonitor } from "@/components/live-monitor";

export default function MonitorPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="LIVE MONITOR" title="Tokens and" accent="traffic">
        How many AI tokens the team is using, and every API request the backend receives and sends — to whom, and where.
      </PageHeader>
      <LiveMonitor />
    </div>
  );
}
