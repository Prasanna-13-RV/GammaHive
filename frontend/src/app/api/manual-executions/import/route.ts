import { NextResponse, type NextRequest } from "next/server";

import { createClient } from "@/lib/supabase/server";
import { isSameOrigin } from "@/lib/same-origin";
import { getAuthUser } from "@/lib/supabase/auth-user";

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return NextResponse.json({ error: "Invalid request origin." }, { status: 403 });
  }
  const supabase = await createClient();
  const { data: { user }, error } = await getAuthUser(supabase);
  if (error || !user) return NextResponse.json({ error: "Sign in to import records." }, { status: 401 });
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) return NextResponse.json({ error: "Your session has expired." }, { status: 401 });
  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  if (typeof input !== "object" || input === null || !("action" in input) || !("data" in input) ||
    (input.action !== "preview" && input.action !== "preview_xlsx" && input.action !== "import")) {
    return NextResponse.json({ error: "Invalid import request." }, { status: 400 });
  }
  const body = JSON.stringify(input.data);
  if (!body || body.length > 175_000) return NextResponse.json({ error: "Input is too large." }, { status: 413 });
  try {
    const path = input.action === "preview" ? "/api/v1/manual-executions/import/preview" :
      input.action === "preview_xlsx" ? "/api/v1/manual-executions/import/preview-xlsx" : "/api/v1/manual-executions/import";
    const url = new URL(path, process.env.BACKEND_API_URL ?? "http://localhost:8000");
    const response = await fetch(url, {
      method: "POST",
      headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(20_000),
    });
    const result: unknown = await response.json();
    if (!response.ok) {
      const detail = typeof result === "object" && result !== null && "detail" in result ? result.detail : null;
      return NextResponse.json({
        error: typeof detail === "string" ? detail : "Check the import fields and try again.",
      }, { status: response.status });
    }
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Execution import service is unavailable." }, { status: 503 });
  }
}
