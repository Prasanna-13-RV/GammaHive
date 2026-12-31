import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function GET(request: NextRequest) {
  const coin = request.nextUrl.searchParams.get("coin");
  if (!coin || !/^[A-Z0-9]{2,12}$/.test(coin)) return NextResponse.json({ detail: "Invalid coin." }, { status: 400 });
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ detail: "Your session has expired." }, { status: 401 });
  try {
    const url = new URL(`/api/v1/integrations/coindcx/spot/B-${coin}_USDT/candles`, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    url.searchParams.set("interval", "1h");
    url.searchParams.set("limit", "24");
    const upstream = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` }, cache: "no-store",
      redirect: "error", signal: AbortSignal.timeout(30_000),
    });
    return NextResponse.json(await upstream.json(), { status: upstream.status });
  } catch {
    return NextResponse.json({ detail: "Candle history unavailable." }, { status: 503 });
  }
}
