"use client";

import { LoaderCircle, LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { createClient } from "@/lib/supabase/client";

export function SignOutButton() {
  const router = useRouter();
  const [errorMessage, setErrorMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function signOut() {
    setBusy(true);
    setErrorMessage("");
    try {
      const { error } = await createClient().auth.signOut();
      if (error) {
        setErrorMessage(error.message);
        return;
      }
      router.replace("/login");
      router.refresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Unable to sign out.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {errorMessage && <span aria-live="polite" className="signout-error">{errorMessage}</span>}
      <button
        aria-label="Sign out"
        className="signout-button"
        disabled={busy}
        onClick={signOut}
        title="Sign out"
        type="button"
      >
        {busy ? <LoaderCircle className="spin" size={17} /> : <LogOut size={17} />}
      </button>
    </>
  );
}
