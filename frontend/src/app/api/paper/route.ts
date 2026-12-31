import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

const BACKEND = process.env.BACKEND_API_URL ?? "http://localhost:8000";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function token(): Promise<string | null> {
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return null;
  const { data: { session } } = await supabase.auth.getSession();
  return session?.access_token ?? null;
}

async function forward(path: string, method: "GET" | "POST", jwt: string, body?: unknown) {
  try {
    const response = await fetch(new URL(path, BACKEND), {
      method,
      headers: { Authorization: `Bearer ${jwt}`, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(25_000),
    });
    const data: unknown = await response.json().catch(() => ({}));
    return NextResponse.json(data, { status: response.status });
  } catch {
    return NextResponse.json({ detail: "Paper trading service is unavailable." }, { status: 503 });
  }
}

export async function GET() {
  const jwt = await token();
  if (!jwt) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  return forward("/api/v1/paper", "GET", jwt);
}

// POST { action: "open" | "close" | "reset", ... } with an explicit allow-list per action.
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  const jwt = await token();
  if (!jwt) return NextResponse.json({ detail: "Sign in first." }, { status: 401 });
  let input: Record<string, unknown>;
  try {
    const parsed: unknown = await request.json();
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error();
    input = parsed as Record<string, unknown>;
  } catch {
    return NextResponse.json({ detail: "Invalid request." }, { status: 400 });
  }
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  if (input.action === "open") {
    return forward("/api/v1/paper/open", "POST", jwt, {
      pair: input.pair, venue: input.venue, side: input.side, margin: num(input.margin),
      leverage: num(input.leverage) ?? 1, stop: num(input.stop), target: num(input.target),
      source: input.source === "verdict" ? "verdict" : "manual",
    });
  }
  if (input.action === "close" && typeof input.id === "string" && UUID.test(input.id)) {
    return forward(`/api/v1/paper/close/${input.id}`, "POST", jwt, {});
  }
  if (input.action === "reset") {
    return forward("/api/v1/paper/reset", "POST", jwt, { starting_cash: num(input.starting_cash) ?? 1000 });
  }
  return NextResponse.json({ detail: "Unknown action." }, { status: 400 });
}
