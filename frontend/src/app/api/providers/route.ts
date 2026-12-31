import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function GET(request: NextRequest) {
  const provider = request.nextUrl.searchParams.get("provider");
  if (provider !== "ollama" && provider !== "gemini" && provider !== "claude" && provider !== "copilot") {
    return NextResponse.json({ error: "Unsupported provider." }, { status: 400 });
  }
  const supabase = await createClient();
  const { data: { user }, error } = await getAuthUser(supabase);
  if (error || !user) {
    return NextResponse.json({ error: "Sign in to inspect providers." }, { status: 401 });
  }
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) {
    return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  }
  try {
    const url = new URL(`/api/v1/ai/${provider}/models`, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(25_000),
    });
    const result: unknown = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Provider service is unavailable." }, { status: 503 });
  }
}

// Claude / Copilot CLI: one tiny real prompt to prove the full path works (uses a little of your quota).
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return NextResponse.json({ error: "Invalid request origin." }, { status: 403 });
  const supabase = await createClient();
  const { data: { user } } = await getAuthUser(supabase);
  if (!user) return NextResponse.json({ error: "Sign in to inspect providers." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  try {
    const which = request.nextUrl.searchParams.get("provider") === "copilot" ? "copilot" : "claude";
    const url = new URL(`/api/v1/ai/${which}/test`, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      method: "POST", headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(120_000),
    });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch {
    return NextResponse.json({ error: "Provider service is unavailable." }, { status: 503 });
  }
}
