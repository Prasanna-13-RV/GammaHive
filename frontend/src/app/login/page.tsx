"use client";

import { Eye, EyeOff, Layers3, LockKeyhole, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { ThemeToggle } from "@/components/theme-toggle";
import { createClient } from "@/lib/supabase/client";

type AuthMessage = {
  tone: "error" | "success";
  text: string;
} | null;

export default function LoginPage() {
  const router = useRouter();
  const [isSignUp, setIsSignUp] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [message, setMessage] = useState<AuthMessage>(null);
  const [busy, setBusy] = useState(false);

  const isSupabaseConfigured = Boolean(
    process.env.NEXT_PUBLIC_SUPABASE_URL &&
    (process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ||
      process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY),
  );

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage(null);
    setBusy(true);
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");

    try {
      const supabase = createClient();
      if (isSignUp) {
        const { data, error } = await supabase.auth.signUp({ email, password });
        if (error) throw error;
        if (!data.session) {
          setMessage({
            tone: "success",
            text: "Account created. Check your email to confirm your address, then sign in.",
          });
        } else {
          router.replace("/");
          router.refresh();
        }
      } else {
        const { error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error;
        router.replace("/");
        router.refresh();
      }
    } catch (error) {
      setMessage({
        tone: "error",
        text: error instanceof Error ? error.message : "Authentication failed. Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-theme"><ThemeToggle /></div>
      <div className="auth-layout">
        <section className="auth-story">
          <Link className="brand" href="/">
            <span className="brand-mark"><Layers3 size={20} strokeWidth={2.2} /></span>
            <span className="brand-copy">
              <strong>GammaHive</strong>
              <small>AI trading desk</small>
            </span>
          </Link>
          <div className="auth-story-content">
            <div className="auth-story-art" aria-hidden="true">
              <span className="story-orbit story-orbit-one" />
              <span className="story-orbit story-orbit-two" />
              <span className="story-orb story-orb-lavender" />
              <span className="story-orb story-orb-blue" />
              <span className="story-orb story-orb-peach" />
              <span className="story-art-center"><Sparkles size={27} /></span>
            </div>
            <span className="eyebrow">A MORE THOUGHTFUL WAY TO RESEARCH</span>
            <h1>Clarity in a<br /><span>complex market.</span></h1>
            <p>
              A private workspace for evidence-led crypto research, considered
              decisions, and risk-first thinking.
            </p>
          </div>
          <div className="auth-story-footer">
            <LockKeyhole size={14} />
            <span>Your workspace is private and human-controlled.</span>
          </div>
        </section>

        <section aria-labelledby="auth-heading" className="auth-card">
          <div className="auth-card-top">
            <span className="auth-mobile-mark"><Layers3 size={19} /></span>
            <span className="auth-step">{isSignUp ? "GET STARTED" : "WELCOME BACK"}</span>
          </div>
          <h2 id="auth-heading">{isSignUp ? "Create your account" : "Sign in to GammaHive"}</h2>
          <p className="auth-intro">
            {isSignUp
              ? "Set up your private research workspace."
              : "Your thoughtful research workspace is waiting."}
          </p>

          {!isSupabaseConfigured && (
            <div className="auth-message error" role="alert">
              Add your Supabase URL and publishable key to the root <code>.env</code> file to enable sign-in.
            </div>
          )}

          <form className="auth-form" onSubmit={handleSubmit}>
            <label className="field-label" htmlFor="email">Email address</label>
            <input
              autoComplete="email"
              className="auth-input"
              id="email"
              name="email"
              placeholder="you@example.com"
              required
              type="email"
            />

            <div className="password-label-row">
              <label className="field-label" htmlFor="password">Password</label>
              <span className="password-hint">{isSignUp ? "At least 8 characters" : "Keep your password private"}</span>
            </div>
            <div className="password-field">
              <input
                autoComplete={isSignUp ? "new-password" : "current-password"}
                className="auth-input"
                id="password"
                minLength={isSignUp ? 8 : undefined}
                name="password"
                placeholder="Enter your password"
                required
                type={showPassword ? "text" : "password"}
              />
              <button
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                className="password-visibility"
                onClick={() => setShowPassword(!showPassword)}
                type="button"
              >
                {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>

            {message && (
              <div aria-live="polite" className={`auth-message ${message.tone}`} role={message.tone === "error" ? "alert" : "status"}>
                {message.text}
              </div>
            )}

            <button className="auth-submit" disabled={busy || !isSupabaseConfigured} type="submit">
              <span>{busy ? "Please wait..." : isSignUp ? "Create account" : "Sign in securely"}</span>
              {busy ? <span aria-hidden="true" className="loading-spinner" /> : <span aria-hidden="true" className="submit-arrow">→</span>}
            </button>
          </form>

          <div className="auth-divider"><span>SECURE ACCOUNT ACCESS</span></div>
          <p className="auth-switch-copy">
            {isSignUp ? "Already have an account?" : "New to GammaHive?"}
            <button
              className="auth-switch"
              onClick={() => { setIsSignUp(!isSignUp); setMessage(null); }}
              type="button"
            >
              {isSignUp ? "Sign in" : "Create an account"}
            </button>
          </p>
          <p className="auth-disclaimer">Paper runs use simulated money. Real orders always need your approval.</p>
        </section>
      </div>
    </main>
  );
}
