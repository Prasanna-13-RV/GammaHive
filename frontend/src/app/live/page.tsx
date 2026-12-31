import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { LiveDesk } from "@/components/live-desk";

export default function LivePage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="TRADE DESK · REAL MONEY" title="Trade futures," accent="your way">
        Build an order and see every number from live data (size, fees, break-even, liquidation, worst and best case) before you approve it.
        Nothing is sent without your explicit approval, including tickets proposed by real-account runs. Practise first on the <Link href="/paper">practice account</Link>.
      </PageHeader>
      <LiveDesk />
    </div>
  );
}
