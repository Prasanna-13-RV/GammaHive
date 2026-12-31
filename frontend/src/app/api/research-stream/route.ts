import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

// Streams newline-delimited JSON events (agent status, chat, final result) from the backend.
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return NextResponse.json({ error: "Invalid request origin." }, { status: 403 });
  }
  const supabase = await createClient();
  const { data: { user }, error: authError } = await getAuthUser(supabase);
  if (authError || !user) return NextResponse.json({ error: "Sign in to run research." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });

  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  const record = typeof input === "object" && input !== null ? (input as Record<string, unknown>) : {};
  const pair = record.pair;
  if (typeof pair !== "string" || !/^B-[A-Z0-9]{1,15}_USDT$/.test(pair)) {
    return NextResponse.json({ error: "Unsupported instrument." }, { status: 400 });
  }
  const budget = record.budget;
  if (budget !== null && budget !== undefined &&
    (typeof budget !== "number" || !Number.isFinite(budget) || budget <= 0 || budget > 1e9)) {
    return NextResponse.json({ error: "Enter a budget greater than zero." }, { status: 400 });
  }
  const includePortfolio = record.include_portfolio === true;
  const budgetCurrency = record.budget_currency === "INR" ? "INR" : "USDT";

  try {
    const url = new URL(`/api/v1/agents/research-stream/${pair}`, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const upstream = await fetch(url, {
      method: "POST",
      headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ budget: budget ?? null, budget_currency: budgetCurrency, include_portfolio: includePortfolio }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(90_000),
    });
    if (!upstream.ok || !upstream.body) {
      const detail: unknown = await upstream.json().catch(() => ({}));
      return NextResponse.json(detail, { status: upstream.status });
    }
    return new Response(upstream.body, {
      headers: { "Content-Type": "application/x-ndjson", "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ error: "Research service is unavailable." }, { status: 503 });
  }
}
