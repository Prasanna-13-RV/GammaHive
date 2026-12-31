# AI providers

The Providers page checks available providers and configures the strategist, reviewer and advisor models. Claude Code and GitHub Copilot use the backend host's CLI authentication, which is shared between users. They are disabled by default; `ALLOW_SHARED_CLI_PROVIDERS=1` is an explicit opt-in for trusted single-user installations only. Existing agent defaults select Claude, so configure each AI agent to use Gemini for a shared deployment. Ollama model discovery uses the local Ollama service. Coin research can run without an AI review.

## Gemini

Apply `backend/alembic/manual/supabase_gemini_credentials.sql` once in the intended Supabase project's SQL Editor. Restart the backend to load the updated application, then add your own Gemini API key in Settings. The application does not read a global `GEMINI_API_KEY`. Use Providers to check your connection and choose an available Gemini model for each agent.

When changing an agent's provider, select or enter a model ID as well; the Save selection button remains disabled while it is empty. The model input suggests IDs from the selected provider when discovery succeeds. These suggestions do not guarantee that a model supports the requested operation.

The backend encrypts each user's key with the backend-only `COINDCX_ENCRYPTION_KEY` before storing ciphertext in Supabase. Despite the name, that key protects both CoinDCX and Gemini credentials; back it up separately from Supabase. Losing it makes both sets of credentials unreadable. Keep it and the Supabase service-role key private, use TLS outside the local machine, and never enter keys into chat.

Gemini requests send the prompt to Google. A coin review uses public spot indicators; trading and advisor requests may contain account and trading information. Review Google's terms and your privacy requirements before enabling them.

Gemini does not report authoritative dollar charges in its responses. Gemini calls count against a run's call limit, but their charges are **not** included in the displayed reported USD usage or controlled by the run's USD cap. Check your Google billing and quotas separately. Provider discovery and inference can incur quota or charges.

Provider failures are reported rather than silently substituted. Model output is untrusted and must pass application validation and risk checks; it is not a guarantee of trading performance.
