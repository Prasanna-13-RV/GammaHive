"use client";

import { useEffect, useState } from "react";

import { SettingsSecretField } from "@/components/settings-secret-field";
import { createClient } from "@/lib/supabase/client";

export function CoinDCXSettings() {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [password, setPassword] = useState("");
  const [unlocked, setUnlocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch("/api/settings/coindcx", { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error();
        const data: unknown = await response.json();
        if (!data || typeof data !== "object" || !("configured" in data) || typeof data.configured !== "boolean") throw new Error();
        setConfigured(data.configured);
      } catch {
        if (!controller.signal.aborted) setError("Could not load CoinDCX settings.");
      }
    }
    void load();
    return () => controller.abort();
  }, []);

  async function verifyPassword(): Promise<boolean> {
    if (!password) { setError("Enter your GammaHive password to continue."); return false; }
    const supabase = createClient();
    const { data: { user }, error: userError } = await supabase.auth.getUser();
    if (userError || !user?.email) { setError("Sign in again before changing your credentials."); return false; }
    const { data, error: authError } = await supabase.auth.signInWithPassword({ email: user.email, password });
    if (authError || data.user?.id !== user.id) { setError("Could not verify your password."); return false; }
    return true;
  }

  function lock() {
    setApiKey(""); setApiSecret(""); setPassword("");
    setUnlocked(false);
  }

  async function unlock() {
    setError(""); setMessage("");
    setBusy(true);
    try {
      if (!await verifyPassword()) return;
      const response = await fetch("/api/settings/coindcx", { method: "POST", cache: "no-store" });
      if (!response.ok) {
        if (response.status === 404) setConfigured(false);
        setError(response.status === 403 ? "Please verify your password again." : "Could not load saved credentials.");
        return;
      }
      const data: unknown = await response.json();
      if (!data || typeof data !== "object" || !("api_key" in data) || typeof data.api_key !== "string"
          || !("api_secret" in data) || typeof data.api_secret !== "string") {
        throw new Error("Invalid credential response.");
      }
      setApiKey(data.api_key); setApiSecret(data.api_secret); setPassword("");
      setUnlocked(true);
      setMessage("Credentials unlocked. Use the eye buttons to show them.");
    } catch {
      setError("Could not load saved credentials.");
    } finally {
      setBusy(false);
    }
  }

  async function change(remove: boolean) {
    setError(""); setMessage("");
    if (!password) { setError("Enter your current password to continue."); return; }
    if (!remove && (!apiKey || !apiSecret)) { setError("Enter both the API key and secret."); return; }
    if (remove && !window.confirm("Remove your saved CoinDCX credentials?")) return;
    setBusy(true);
    try {
      if (!await verifyPassword()) return;
      const response = await fetch("/api/settings/coindcx", {
        method: remove ? "DELETE" : "PUT", cache: "no-store",
        headers: remove ? undefined : { "Content-Type": "application/json" },
        body: remove ? undefined : JSON.stringify({ api_key: apiKey, api_secret: apiSecret }),
      });
      if (!response.ok) {
        setError(response.status === 403 ? "Please verify your password again." : "Could not update CoinDCX credentials.");
        return;
      }
      setConfigured(!remove);
      lock();
      setMessage(remove ? "CoinDCX credentials removed." : "CoinDCX credentials saved.");
    } catch {
      setError("Could not update CoinDCX credentials. Please check the saved status before retrying.");
    } finally {
      setBusy(false);
    }
  }

  async function testConnection() {
    setError(""); setMessage("");
    if ((apiKey && !apiSecret) || (!apiKey && apiSecret)) { setError("Enter both the API key and secret."); return; }
    if (!apiKey && !configured) { setError("Enter credentials or save them first."); return; }
    setBusy(true);
    try {
      if (!await verifyPassword()) return;
      const response = await fetch("/api/settings/coindcx/test", {
        method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(apiKey && apiSecret ? { api_key: apiKey, api_secret: apiSecret } : {}),
      });
      const data: unknown = await response.json();
      if (response.ok && data && typeof data === "object" && "connected" in data && data.connected === true) {
        setMessage("Connected: CoinDCX accepted a read-only spot balance request. This does not verify futures or trading permissions.");
      } else {
        const detail = data && typeof data === "object" && "detail" in data && typeof data.detail === "string" ? data.detail : "";
        setError(response.status === 404 && detail === "Not Found"
          ? "The running backend does not have the connection test yet. Restart GammaHive, then try again."
          : detail || "CoinDCX connection test failed.");
      }
    } catch { setError("CoinDCX connection test could not be reached."); } finally { setBusy(false); }
  }

  const canEdit = configured === false || unlocked;

  return (
    <section className="surface-card profile-card">
      <h2>CoinDCX connection</h2>
      <p>{configured === null ? "Checking connection settings..." : configured ? "Credentials are saved for your account." : "No credentials saved."}</p>
      <p className="options-foot">Encrypted before storage in Supabase. Verify your GammaHive password to view or edit saved values. Use read-only keys unless you intentionally enable real trading; never allow withdrawals.</p>
      <div className="settings-guide">
        <h3>Get your CoinDCX API credentials</h3>
        <ol>
          <li>Sign in to CoinDCX and open your account&apos;s API key management page. Its location may change; consult CoinDCX Help if needed.</li>
          <li>Create a key and complete CoinDCX&apos;s security verification. Enable read access for the connection test. Enable trading access only if you intend to place real orders; never enable withdrawals.</li>
          <li>Configure any required IP allowlist using your backend&apos;s outbound IP. Copy the API key and secret securely; CoinDCX may show the secret only once.</li>
          <li>Enter them below with your GammaHive password, then test and save. Never share them in chat or screenshots.</li>
        </ol>
        <p>Testing checks spot read access only; it does not verify futures or order permissions.</p>
      </div>
      <form className="profile-form" onSubmit={(event) => { event.preventDefault(); void change(false); }}>
        <SettingsSecretField key={`key-${canEdit}`} id="coindcx-key" label="API key" autoComplete="off" maxLength={512}
          value={apiKey} onChange={(e) => setApiKey(e.target.value)} disabled={busy || !canEdit}
          placeholder={configured && !unlocked ? "Saved - unlock to view or edit" : "Enter API key"} />
        <SettingsSecretField key={`secret-${canEdit}`} id="coindcx-secret" label="API secret" autoComplete="off" maxLength={512}
          value={apiSecret} onChange={(e) => setApiSecret(e.target.value)} disabled={busy || !canEdit}
          placeholder={configured && !unlocked ? "Saved - unlock to view or edit" : "Enter API secret"} />
        <SettingsSecretField id="coindcx-password" label="GammaHive password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required disabled={busy} />
        <div className="credential-actions">
          {configured && !unlocked && <button className="office-primary" type="button" disabled={busy} onClick={() => void unlock()}>Unlock to view or edit</button>}
          {canEdit && <button className="office-primary" type="submit" disabled={busy}>{busy ? "Please wait..." : configured ? "Save changes" : "Save credentials"}</button>}
          <button className="office-ghost" type="button" disabled={busy} onClick={() => void testConnection()}>Test connection</button>
          {configured && unlocked && <button className="office-ghost" type="button" disabled={busy} onClick={() => { lock(); setMessage(""); setError(""); }}>Lock</button>}
          {configured && <button className="office-ghost" type="button" disabled={busy} onClick={() => void change(true)}>Remove credentials</button>}
        </div>
      </form>
      {error && <p className="research-error" role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
