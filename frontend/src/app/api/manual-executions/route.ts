import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

async function forward(method: "GET" | "POST", body?: string) {
  const supabase = await createClient();
  const { data: { user }, error } = await getAuthUser(supabase);
  if (error || !user) {
    return NextResponse.json({ error: "Sign in to use execution records." }, { status: 401 });
  }
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) {
    return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  }
  try {
    const url = new URL("/api/v1/manual-executions", process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      method,
      headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10_000),
    });
    const data: unknown = await response.json();
    if (!response.ok) {
      const detail = typeof data === "object" && data !== null && "detail" in data ? data.detail : null;
      return NextResponse.json({
        error: typeof detail === "string" ? detail : "Check the entered details and try again.",
      }, { status: response.status });
    }
    return NextResponse.json(data, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Execution records service is unavailable." }, { status: 503 });
  }
}

export async function GET() {
  return forward("GET");
}

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return NextResponse.json({ error: "Invalid request origin." }, { status: 403 });
  }
  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  const body = JSON.stringify(input);
  if (body.length > 8192) {
    return NextResponse.json({ error: "Input is too large." }, { status: 413 });
  }
  return forward("POST", body);
}
