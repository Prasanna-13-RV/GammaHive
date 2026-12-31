# Security

## Implemented foundation

- Supabase publishable/anon credentials are used only in the browser.
- `SUPABASE_SECRET_KEY` is required in `supabase_https` mode only and stays on the backend; never expose it through `NEXT_PUBLIC_*` variables.
- Next.js imports only the three `NEXT_PUBLIC_SUPABASE_*` values from the root `.env`; other server secrets are not copied into the frontend process.
- Backend identity routes require a bearer token and verify JWT issuer, audience, expiry, signature, and subject.
- Asymmetric keys are fetched from the configured Supabase JWKS endpoint. Legacy HS256 verification is optional and requires a backend-only secret.
- CORS origins are configurable; the sample is local-development-only.
- The initial profile table enables row-level security and restricts authenticated row access to `auth.uid()`.

## Operational requirements

Keep `.env` and database credentials private. Use SSL to connect to Supabase PostgreSQL. Rotate credentials using Supabase controls. Do not log bearer tokens, passwords, database URLs, prompts containing sensitive data, or exchange secrets. Production deployments require HTTPS, explicit CORS origins, rate limiting, CSRF/session review, hardened headers, dependency scanning, and an independent security review.

The backend migration connection can have elevated PostgreSQL privileges and bypass RLS; data queries must enforce user ownership in the application or use appropriately scoped database roles.

HTTPS mode uses the server-only Supabase service role, which bypasses RLS. Backend routes must check the verified user ID; the background runner operates without a user session. Privileged database functions are executable only by `service_role`. Compromise of this key exposes all application records, so restrict backend-host access and rotate the key if exposed.

Research runs are user-owned business data. The backend checks the verified user ID when saving and retrieving them; the table has RLS enabled and no direct client grants. This design requires a backend role that owns the table or can bypass RLS. Runs currently have no automatic retention limit or deletion interface.

## AI and exchange boundaries

AI outputs are untrusted. Agents must not receive broker credentials or arbitrary OS/shell access. Exchange integrations must use documented endpoints and least privilege. Options order placement is not implemented. Never expose a database or exchange secret through `NEXT_PUBLIC_*`.
