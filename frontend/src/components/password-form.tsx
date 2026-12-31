"use client";

import { useState } from "react";

import { SettingsSecretField } from "@/components/settings-secret-field";
import { createClient } from "@/lib/supabase/client";

export function PasswordForm() {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(""); setMessage("");
    if (password !== confirmation) { setError("New passwords do not match."); return; }
    if (password.length < 8) { setError("Use at least 8 characters."); return; }
    setBusy(true);
    try {
      const supabase = createClient();
      const { data: { user }, error: userError } = await supabase.auth.getUser();
      if (userError || !user?.email) { setError("Sign in again before changing your password."); return; }
      const { data, error: authError } = await supabase.auth.signInWithPassword({ email: user.email, password: current });
      if (authError || data.user?.id !== user.id) { setError("Could not verify your current password."); return; }
      const { error: updateError } = await supabase.auth.updateUser({ password });
      if (updateError) { setError(updateError.message); return; }
      setCurrent(""); setPassword(""); setConfirmation("");
      setMessage("Password updated.");
    } catch {
      setError("Could not change your password. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="surface-card profile-card">
      <h2>Change password</h2>
      <p className="options-foot">Update the password you use to sign in to GammaHive.</p>
      <form onSubmit={save} className="profile-form">
        <SettingsSecretField id="current-password" label="Current password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required disabled={busy} />
        <SettingsSecretField id="new-password" label="New password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={8} required disabled={busy} />
        <SettingsSecretField id="confirm-password" label="Confirm new password" autoComplete="new-password" value={confirmation} onChange={(e) => setConfirmation(e.target.value)} minLength={8} required disabled={busy} />
        <button className="office-primary" type="submit" disabled={busy}>{busy ? "Updating..." : "Change password"}</button>
      </form>
      {error && <p className="research-error" role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
