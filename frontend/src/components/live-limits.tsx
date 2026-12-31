"use client";

import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";
import { SettingsSecretField } from "@/components/settings-secret-field";

type Limits = { max_margin_usdt: number; max_leverage: number; server_max_margin_usdt: number; server_max_leverage: number };
function isLimits(value: unknown): value is Limits {
  if (!value || typeof value !== "object") return false;
  const data = value as Record<string, unknown>;
  return ["max_margin_usdt", "max_leverage", "server_max_margin_usdt", "server_max_leverage"]
    .every((key) => typeof data[key] === "number" && Number.isFinite(data[key]));
}

export function LiveLimits() {
  const [limits, setLimits] = useState<Limits | null>(null);
  const [margin, setMargin] = useState("");
  const [leverage, setLeverage] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/live/limits", { cache: "no-store", signal: controller.signal }).then(async (response) => {
      const data: unknown = await response.json();
      if (!response.ok || !isLimits(data)) throw new Error();
      setLimits(data); setMargin(String(data.max_margin_usdt)); setLeverage(String(data.max_leverage));
    }).catch(() => { if (!controller.signal.aborted) setMessage("Live limits could not be loaded. Check the database setup."); });
    return () => controller.abort();
  }, []);

  async function save() {
    setMessage(""); setBusy(true);
    try {
      const supabase = createClient();
      const { data: { user }, error } = await supabase.auth.getUser();
      if (error || !user?.email || !password) { setMessage("Enter your password and sign in again if needed."); return; }
      const { data, error: authError } = await supabase.auth.signInWithPassword({ email: user.email, password });
      if (authError || data.user?.id !== user.id) { setMessage("Could not verify your password."); return; }
      const response = await fetch("/api/live/limits", { method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ max_margin_usdt: Number(margin), max_leverage: Number(leverage) }) });
      const result: unknown = await response.json();
      if (!response.ok || !isLimits(result)) {
        setMessage(result && typeof result === "object" && "detail" in result && typeof result.detail === "string"
          ? result.detail : "Limits could not be saved.");
        return;
      }
      setLimits(result); setPassword(""); setMessage("Live limits saved.");
    } catch { setMessage("Limits could not be saved. Reload before retrying."); } finally { setBusy(false); }
  }

  return <section className="surface-card profile-card">
    <h2>Live trading limits</h2>
    <p>These are your per-order limits, not a guarantee against loss. Server and exchange limits remain upper bounds.</p>
    {limits && <form className="profile-form" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <label>Maximum margin (USDT equivalent)<input type="number" min="0.000001" step="any" max={limits.server_max_margin_usdt} value={margin} onChange={(event) => setMargin(event.target.value)} required /></label>
      <label>Maximum leverage<input type="number" min="1" step="1" max={limits.server_max_leverage} value={leverage} onChange={(event) => setLeverage(event.target.value)} required /></label>
      <p className="options-foot">Server maximums: {limits.server_max_margin_usdt} USDT and {limits.server_max_leverage}x. Your limits can be lower, never higher.</p>
      <SettingsSecretField id="live-limits-password" label="GammaHive password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required disabled={busy} />
      <button className="office-primary" type="submit" disabled={busy}>Save limits</button>
    </form>}
    {message && <p role="status">{message}</p>}
  </section>;
}
