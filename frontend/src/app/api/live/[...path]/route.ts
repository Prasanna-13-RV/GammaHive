import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

const BACKEND = process.env.BACKEND_API_URL ?? "http://localhost:8000";
const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
// Only these live-trading endpoints are reachable through this proxy.
const ALLOWED = new RegExp(
  "^(status|quote|limits|tickets|positions|tickets/" + ID + "/(approve|decline|protect|review)|positions/[A-Za-z0-9-]{8,64}/(close-ticket|adjust-ticket))$",
);

async function handle(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path: parts } = await context.params;
  const path = parts.join("/");
  if (!ALLOWED.test(path)) return NextResponse.json({ detail: "Not found." }, { status: 404 });
  const method = request.method;
  if (method !== "GET") {
    if (!isSameOrigin(request)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  }
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ detail: "Your session has expired." }, { status: 401 });

  let body: string | undefined;
  if (method === "POST") {
    body = await request.text();
    if (body.length > 20_000) return NextResponse.json({ detail: "Request too large." }, { status: 413 });
  }
  const url = new URL(`/api/v1/live/${path}`, BACKEND);
  if (method === "GET") request.nextUrl.searchParams.forEach((v, k) => url.searchParams.set(k, v));
  try {
    const upstream = await fetch(url, {
      method,
      headers: { Authorization: `Bearer ${session.access_token}`, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body === "" ? "{}" : body,
      cache: "no-store", redirect: "error",
      // approving an order waits for the exchange (several seconds), so allow longer than other calls
      signal: AbortSignal.timeout(60_000),
    });
    return new Response(upstream.body, { status: upstream.status, headers: { "Content-Type": upstream.headers.get("content-type") ?? "application/json", "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ detail: "The trading service is unavailable." }, { status: 503 });
  }
}

export { handle as GET, handle as POST };
