import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

const BACKEND = process.env.BACKEND_API_URL ?? "http://localhost:8000";
const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
// Only these backend paths are reachable through this proxy.
const ALLOWED = new RegExp(
  "^(" +
    "agents|agents/import|agents/[a-z]{3,12}/(export|reset|name|model|model/test)|market-review|export|proposals|proposals/" + ID + "/(approve|reject)" +
    "|sessions|sessions/" + ID + "|sessions/" + ID + "/(events|paper|pause|resume|stop|run-now|edit)|goals/(research|start)|advisor/(review|learn)|usage|telemetry" +
  ")$",
);

function backendPath(path: string): string {
  return /^(sessions|goals|advisor|usage$|telemetry$)/.test(path) ? `/api/v1/${path}` : `/api/v1/team/${path}`;
}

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
    if (body.length > 60_000) return NextResponse.json({ detail: "Request too large." }, { status: 413 });
  }
  const url = new URL(backendPath(path), BACKEND);
  if (method === "GET") request.nextUrl.searchParams.forEach((v, k) => url.searchParams.set(k, v));
  try {
    const upstream = await fetch(url, {
      method,
      headers: { Authorization: `Bearer ${session.access_token}`, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body === "" ? "{}" : body,
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(path === "market-review" ? 210_000 : 90_000),
    });
    const headers = new Headers({ "Cache-Control": "no-store" });
    for (const name of ["content-type", "content-disposition"]) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return NextResponse.json({ detail: "The AI team service is unavailable." }, { status: 503 });
  }
}

export { handle as GET, handle as POST, handle as DELETE };
