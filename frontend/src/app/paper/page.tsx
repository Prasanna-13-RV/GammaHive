import { PageHeader } from "@/components/page-header";
import { PaperTrading } from "@/components/paper-trading";

export default function PaperPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="PAPER MONEY · NOTHING IS BOUGHT" title="Practice" accent="account">
        A manual mock-trading desk with simulated money and live CoinDCX prices. AI runs each get their own separate paper account.
      </PageHeader>
      <PaperTrading />
    </div>
  );
}
