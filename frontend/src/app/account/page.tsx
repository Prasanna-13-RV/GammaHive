import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { CoinDCXAccount } from "@/components/ai-office";
import { AccountAdvisor } from "@/components/account-advisor";

export default function AccountPage() {
  return (
    <div className="page-stack">
      <PageHeader eyebrow="YOUR COINDCX ACCOUNT · READ ONLY" title="Account" accent="review">
        Balances and positions read from your real CoinDCX account, an AI review of each holding, and lessons from your closed trades.
      </PageHeader>
      <CoinDCXAccount />
      <AccountAdvisor />
      <p className="options-foot">Traded somewhere other than CoinDCX? <Link href="/options">Add those trades to your journal</Link>. Trades placed on CoinDCX are read automatically.</p>
    </div>
  );
}
