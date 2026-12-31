import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";
import { isSameOrigin } from "@/lib/same-origin";

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ detail: "Your session has expired." }, { status: 401 });
  const body = await request.text();
  if (body.length > 4096) return NextResponse.json({ detail: "Request too large." }, { status: 413 });
  try {
    const response = await fetch(new URL("/api/v1/settings/coindcx/test", process.env.BACKEND_API_URL ?? "http://localhost:8000"), {
      method: "POST", body, headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      redirect: "error", cache: "no-store", signal: AbortSignal.timeout(15000),
    });
    return new Response(response.body, { status: response.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ detail: "CoinDCX connection test is unavailable." }, { status: 503 });
  }
}
