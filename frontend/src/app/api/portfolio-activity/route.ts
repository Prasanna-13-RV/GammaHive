import { NextResponse } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function GET() {
  const supabase = await createClient();
  const { data: { user }, error } = await getAuthUser(supabase);
  if (error || !user) return NextResponse.json({ error: "Sign in to view portfolio activity." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  try {
    const url = new URL("/api/v1/agents/portfolio", process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${session.access_token}` },
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15_000),
    });
    const data: unknown = await response.json();
    if (!response.ok) return NextResponse.json({ error: "Portfolio activity is unavailable." }, { status: response.status });
    return NextResponse.json(data);
  } catch {
    return NextResponse.json({ error: "Portfolio activity is unavailable." }, { status: 503 });
  }
}
