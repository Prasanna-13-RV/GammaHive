import type { NextRequest } from "next/server";

// Next dev can report nextUrl.origin as "localhost" while the browser uses 127.0.0.1,
// so compare the Origin header with the Host the browser actually sent.
export function isSameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  let originUrl: URL;
  try {
    originUrl = new URL(origin);
  } catch {
    return false;
  }
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (host && originUrl.host === host) return true;
  return origin === request.nextUrl.origin;
}
