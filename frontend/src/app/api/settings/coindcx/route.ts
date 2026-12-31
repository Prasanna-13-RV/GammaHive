import { NextResponse, type NextRequest } from "next/server";

import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";
import { createClient } from "@/lib/supabase/server";

const BACKEND = process.env.BACKEND_API_URL ?? "http://localhost:8000";

async function handle(request: NextRequest) {
  if (request.method !== "GET" && !isSameOrigin(request)) {
    return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  }
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ detail: "Your session has expired." }, { status: 401 });

  let body: string | undefined;
  if (request.method === "PUT") {
    body = await request.text();
    if (body.length > 4096) return NextResponse.json({ detail: "Request too large." }, { status: 413 });
  }
  try {
    const response = await fetch(new URL("/api/v1/settings/coindcx", BACKEND), {
      method: request.method, body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15000),
      headers: { Authorization: `Bearer ${session.access_token}`, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    });
    return new Response(response.body, {
      status: response.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ detail: "CoinDCX credential storage is unavailable." }, { status: 503 });
  }
}

export { handle as GET, handle as POST, handle as PUT, handle as DELETE };
