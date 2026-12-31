import type { SupabaseClient } from "@supabase/supabase-js";

export type AuthUser = { id: string; email: string | null; displayName: string | null };

// Verifies the session JWT locally with Supabase's cached signing keys (getClaims) instead of a
// network round trip to Supabase Auth on every request (getUser). The backend verifies the token again.
export async function getAuthUser(supabase: Pick<SupabaseClient, "auth">): Promise<{ data: { user: AuthUser | null }; error: Error | null }> {
  try {
    const { data, error } = await supabase.auth.getClaims();
    const claims = data?.claims;
    if (error || !claims?.sub) return { data: { user: null }, error: error ?? new Error("Not signed in.") };
    const metadata = claims.user_metadata;
    const displayName = metadata && typeof metadata === "object" && "display_name" in metadata && typeof metadata.display_name === "string"
      ? metadata.display_name.slice(0, 80).trim() : null;
    return { data: { user: { id: claims.sub, email: typeof claims.email === "string" ? claims.email : null, displayName } }, error: null };
  } catch (error) {
    return { data: { user: null }, error: error instanceof Error ? error : new Error("Not signed in.") };
  }
}
