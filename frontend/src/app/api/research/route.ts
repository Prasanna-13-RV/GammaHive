import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function GET() {
  const supabase = await createClient();
  const { data: { user }, error } = await getAuthUser(supabase);
  if (error || !user) {
    return NextResponse.json({ error: "Sign in to view research history." }, { status: 401 });
  }
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) {
    return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  }
  try {
    const url = new URL("/api/v1/agents/research", process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10_000),
    });
    const result: unknown = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Research history is unavailable." }, { status: 503 });
  }
}

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return NextResponse.json({ error: "Invalid request origin." }, { status: 403 });
  }

  const supabase = await createClient();
  const { data: { user }, error: authError } = await getAuthUser(supabase);
  if (authError || !user) {
    return NextResponse.json({ error: "Sign in to run research." }, { status: 401 });
  }
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) {
    return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  }

  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  const pair = typeof input === "object" && input !== null && "pair" in input
    ? input.pair : null;
  if (pair !== "B-BTC_USDT" && pair !== "B-ETH_USDT") {
    return NextResponse.json({ error: "Unsupported instrument." }, { status: 400 });
  }
  const includePortfolio = typeof input === "object" && input !== null && "include_portfolio" in input
    ? input.include_portfolio : false;
  const manualOption = typeof input === "object" && input !== null && "manual_option" in input
    ? input.manual_option : null;
  if (typeof includePortfolio !== "boolean" ||
    (manualOption !== null && (typeof manualOption !== "object" || Array.isArray(manualOption)))) {
    return NextResponse.json({ error: "Invalid research inputs." }, { status: 400 });
  }
  const body = JSON.stringify({ include_portfolio: includePortfolio, manual_option: manualOption });
  if (body.length > 8192) return NextResponse.json({ error: "Input is too large." }, { status: 413 });

  try {
    const url = new URL(`/api/v1/agents/research/${pair}`, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      method: "POST",
      headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(20_000),
    });
    const result: unknown = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Research service is unavailable." }, { status: 503 });
  }
}
