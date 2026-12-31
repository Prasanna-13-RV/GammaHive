import { NextResponse } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";

// Active CoinDCX USDT-margined perpetuals (INR-margined futures trade the same contracts).
export async function GET() {
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ error: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  try {
    const url = new URL("/api/v1/integrations/coindcx/futures/USDT/instruments", process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15_000),
    });
    if (!response.ok) return NextResponse.json({ error: "Coin list unavailable." }, { status: response.status });
    const data: unknown = await response.json();
    const coins = Array.isArray(data)
      ? data.filter((x): x is string => typeof x === "string" && /^B-[A-Z0-9]{1,15}_USDT$/.test(x)).map((x) => x.slice(2, -5))
      : [];
    return NextResponse.json({ coins: [...new Set(coins)].sort() });
  } catch {
    return NextResponse.json({ error: "Coin list unavailable." }, { status: 503 });
  }
}
