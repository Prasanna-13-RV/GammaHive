"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { createClient } from "@/lib/supabase/client";

export function ProfileForm() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const { data, error } = await createClient().auth.getUser();
        if (!active) return;
        if (error || !data.user) { setError(error?.message ?? "Sign in to edit your profile."); return; }
        setEmail(data.user.email ?? "");
        setName(typeof data.user.user_metadata?.display_name === "string" ? data.user.user_metadata.display_name : "");
      } catch {
        if (active) setError("Could not load your profile from Supabase.");
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, []);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true); setError(""); setMessage("");
    try {
      const { error } = await createClient().auth.updateUser({ data: { display_name: name.trim() } });
      if (error) setError(error.message);
      else { setMessage("Profile saved."); router.refresh(); }
    } catch {
      setError("Could not save your profile to Supabase.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="surface-card profile-card">
      <form onSubmit={save} className="profile-form">
        <label>Email<input value={email} readOnly aria-readonly="true" /></label>
        <label>Display name<input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} disabled={loading || saving} /></label>
        <button className="office-primary" type="submit" disabled={loading || saving}>{saving ? "Saving…" : "Save profile"}</button>
      </form>
      {error && <p className="research-error" role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      <p className="options-foot">Manage AI providers on <Link href="/providers">AI providers</Link> and agent settings on <Link href="/agents">Agent files</Link>.</p>
    </section>
  );
}
