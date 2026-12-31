"use client";

import { useEffect, useState } from "react";

import { SettingsSecretField } from "@/components/settings-secret-field";
import { createClient } from "@/lib/supabase/client";

export function GeminiSettings() {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [key, setKey] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/settings/gemini", { cache: "no-store", signal: controller.signal }).then(async (response) => {
      const data: unknown = await response.json();
      if (!response.ok || !data || typeof data !== "object" || !("configured" in data) || typeof data.configured !== "boolean") throw new Error();
      setConfigured(data.configured);
    }).catch(() => { if (!controller.signal.aborted) setError("Could not load Gemini settings. Check the Supabase setup."); });
    return () => controller.abort();
  }, []);

  async function change(remove: boolean) {
    setError(""); setMessage("");
    if (!password || (!remove && !key)) { setError(remove ? "Enter your password." : "Enter your password and Gemini key."); return; }
    if (remove && !window.confirm("Remove your saved Gemini key?")) return;
    setBusy(true);
    try {
      const supabase = createClient();
      const { data: { user }, error: userError } = await supabase.auth.getUser();
      if (userError || !user?.email) { setError("Sign in again before changing your key."); return; }
      const { data, error: authError } = await supabase.auth.signInWithPassword({ email: user.email, password });
      if (authError || data.user?.id !== user.id) { setError("Could not verify your password."); return; }
      const response = await fetch("/api/settings/gemini", {
        method: remove ? "DELETE" : "PUT", cache: "no-store",
        headers: remove ? undefined : { "Content-Type": "application/json" },
        body: remove ? undefined : JSON.stringify({ api_key: key }),
      });
      const result: unknown = await response.json();
      if (!response.ok) {
        setError(result && typeof result === "object" && "detail" in result && typeof result.detail === "string" ? result.detail : "Could not update the Gemini key.");
        return;
      }
      setConfigured(!remove); setKey(""); setPassword("");
      setMessage(remove ? "Gemini key removed." : "Gemini key saved. Test it on the Providers page.");
    } catch { setError("Could not update Gemini settings."); } finally { setBusy(false); }
  }

  return <section className="surface-card profile-card">
    <h2>Gemini API key</h2>
    <p>{configured === null ? "Checking settings…" : configured ? "A key is saved for your account." : "No key saved."}</p>
    <p className="options-foot">Your key is encrypted by the backend before storage in Supabase. It cannot be displayed again; enter a new key to replace it. Gemini charges are not included in the run&apos;s dollar limit.</p>
    <form className="profile-form" onSubmit={(event) => { event.preventDefault(); void change(false); }}>
      <SettingsSecretField id="gemini-key" label="Gemini API key" autoComplete="off" maxLength={512} value={key} onChange={(event) => setKey(event.target.value)} disabled={busy} placeholder={configured ? "Enter a new key to replace" : "Enter your key"} />
      <SettingsSecretField id="gemini-password" label="GammaHive password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} disabled={busy} required />
      <div className="credential-actions">
        <button type="submit" className="office-primary" disabled={busy}>Save key</button>
        {configured && <button type="button" className="office-ghost" disabled={busy} onClick={() => void change(true)}>Remove key</button>}
      </div>
    </form>
    {error && <p className="research-error" role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
  </section>;
}
