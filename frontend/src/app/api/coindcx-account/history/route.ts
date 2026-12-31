import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function GET(request: NextRequest) {
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ error: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  const pair = request.nextUrl.searchParams.get("pair");
  const url = new URL("/api/v1/integrations/coindcx/account/history", process.env.BACKEND_API_URL ?? "http://localhost:8000");
  if (pair && /^B-[A-Z0-9]{1,15}_USDT$/.test(pair)) url.searchParams.set("pair", pair);
  try {
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(30_000),
    });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch {
    return NextResponse.json({ error: "CoinDCX history is unavailable." }, { status: 503 });
  }
}
