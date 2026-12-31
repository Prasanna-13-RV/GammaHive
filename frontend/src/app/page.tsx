import { Layers3, Plus, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";

import { MarketWatch } from "@/components/market-watch";
import { RunsBoard } from "@/components/runs-board";
import { ThemeToggle } from "@/components/theme-toggle";
import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";
import { selectActiveMarkets, type MarketTicker } from "@/lib/market-watch";

export default async function DashboardPage() {
  const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const supabaseKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!supabaseUrl || !supabaseKey) return <SupabaseSetup />;

  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) redirect("/login");
  const { data: { session } } = await supabase.auth.getSession();
  const marketSnapshot = await getMarketSnapshot(session?.access_token ?? null);
  const name = user.displayName || (user.email ?? "trader").split("@")[0].split(/[._-]/)[0];

  return (
    <>
      <section className="hero-banner">
        <div>
          <span className="eyebrow">YOUR AI TRADING DESK</span>
          <h1>Good to see you, <em className="serif-accent">{name}</em>.</h1>
          <p>Every run has its own account and its own story. Practise with paper money, or let the team propose real orders that you approve.</p>
          <div className="hero-actions">
            <Link href="/runs/new" className="office-primary"><Plus size={15} /> New run</Link>
            <Link href="/runs" className="office-ghost">See all runs</Link>
          </div>
        </div>
        <div className="hero-safety"><ShieldCheck size={16} /> Real orders are never sent without your approval</div>
      </section>

      <RunsBoard />

      <section className="dashboard-grid single">
        <MarketWatch key={JSON.stringify(marketSnapshot)} initialTickers={marketSnapshot.tickers} loadError={marketSnapshot.error} />
      </section>

      <footer className="page-footer">
        <span>GammaHive is a research tool, not financial advice.</span>
        <span>{marketSnapshot.tickers.length > 0 ? "CoinDCX public data · You approve every real order" : "Live data unavailable · No sample prices shown"}</span>
      </footer>
    </>
  );
}
async function getMarketSnapshot(accessToken: string | null): Promise<{
  tickers: MarketTicker[];
  error: string | null;
}> {
  if (!accessToken) {
    return { tickers: [], error: "Your authenticated session is unavailable. Refresh and try again." };
  }

  const backendUrl = process.env.BACKEND_API_URL ?? "http://localhost:8000";
  const endpoint = new URL("/api/v1/integrations/coindcx/spot/tickers", backendUrl);

  try {
    const response = await fetch(endpoint, {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
      signal: AbortSignal.timeout(7_500),
    });
    if (!response.ok) {
      return {
        tickers: [],
        error:
          response.status === 401
            ? "Market data access expired. Refresh your signed-in session."
            : "CoinDCX market data is temporarily unavailable.",
      };
    }

    const payload: unknown = await response.json();
    if (!Array.isArray(payload)) {
      return { tickers: [], error: "CoinDCX returned an unexpected market-data response." };
    }

    const tickers = selectActiveMarkets(payload);
    return { tickers, error: null };
  } catch (error) {
    const message =
      error instanceof Error && error.name === "TimeoutError"
        ? "The market-data request timed out. Refresh to try again."
        : "The market-data service could not be reached. Refresh to try again.";
    return { tickers: [], error: message };
  }
}

function SupabaseSetup() {
  return (
    <main className="setup-page">
      <div className="setup-topbar">
        <span className="brand">
          <span className="brand-mark"><Layers3 size={19} strokeWidth={2.2} /></span>
          <span className="brand-copy"><strong>GammaHive</strong><small>AI trading desk</small></span>
        </span>
        <ThemeToggle />
      </div>
      <section className="setup-card">
        <span className="setup-icon"><Layers3 size={22} /></span>
        <span className="eyebrow">ONE-TIME SETUP</span>
        <h1>Connect your Supabase project</h1>
        <p>Authentication and hosted PostgreSQL are configured through your Supabase project.</p>
        <ol>
          <li>Copy the repository-root <code>.env.example</code> to <code>.env</code>.</li>
          <li>Set the Supabase project URL, publishable key, and SSL database connection string.</li>
          <li>Restart the frontend and backend after saving the environment file.</li>
        </ol>
      </section>
    </main>
  );
}