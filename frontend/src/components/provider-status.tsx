"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CheckCircle2, CircleHelp, PlugZap, XCircle } from "lucide-react";

type Provider = "ollama" | "gemini" | "claude" | "copilot";
type Result = { models: string[] } | { error: string };

export function ProviderStatus({ provider }: { provider: Provider }) {
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);

  async function check() {
    setLoading(true);
    setResult(null);
    try {
      const response = await fetch(`/api/providers?provider=${provider}`, { cache: "no-store" });
      const data: unknown = await response.json();
      if (typeof data !== "object" || data === null) {
        setResult({ error: "Unexpected provider response." });
      } else if (response.ok && "models" in data && Array.isArray(data.models) &&
        data.models.every((model: unknown) => typeof model === "string")) {
        setResult({ models: data.models });
      } else {
        const detail = "detail" in data ? data.detail : "error" in data ? data.error : null;
        setResult({ error: typeof detail === "string" ? detail : "Provider is unavailable." });
      }
    } catch {
      setResult({ error: "Provider service could not be reached." });
    } finally {
      setLoading(false);
    }
  }

  const [test, setTest] = useState<string | null>(null);
  async function sendTest() {
    setTest("Sending…");
    try {
      const response = await fetch(`/api/providers?provider=${provider}`, { method: "POST" });
      const data: unknown = await response.json();
      if (response.ok && typeof data === "object" && data !== null && "reply" in data) {
        const d = data as { reply: string; cost_usd: number; tokens: number; ms: number; premium_requests?: number };
        setTest(d.premium_requests !== undefined
          ? `Replied "${d.reply}" · used ${d.premium_requests} Copilot premium request(s)`
          : `Replied "${d.reply}" in ${d.ms} ms · ${d.tokens} tokens · reported cost $${d.cost_usd.toFixed(5)}`);
      } else {
        const detail = typeof data === "object" && data !== null && "detail" in data ? String((data as { detail: unknown }).detail) : "The test failed.";
        setTest(detail);
      }
    } catch {
      setTest("The test could not be reached.");
    }
  }

  const title = { ollama: "Ollama · local", gemini: "Gemini · Google cloud", claude: "Claude CLI · backend host login", copilot: "GitHub Copilot CLI · backend host login" }[provider];
  const help = {
    ollama: "Ollama must be running on the backend host at 127.0.0.1:11434.",
    gemini: "Use your own Google Gemini key, encrypted per account in Supabase. Choose an available model below for your agents.",
    claude: "Uses the backend host's Claude login, shared by all users. Disabled by default; enable only on a trusted single-user installation.",
    copilot: "Uses the backend host's Copilot login, shared by all users. Disabled by default; enable only on a trusted single-user installation.",
  }[provider];
  return (
    <article className={`provider-tile provider-${provider}`}>
      <header className="provider-tile-header">
        <span className="provider-icon" aria-hidden="true">{provider === "claude" ? "C" : provider === "copilot" ? "G" : provider === "gemini" ? "✦" : "O"}</span>
        <span className={`provider-state ${result ? ("error" in result ? "is-error" : "is-ready") : ""}`}>
          {loading ? <CircleHelp size={13} /> : result && !("error" in result) ? <CheckCircle2 size={13} /> : result ? <XCircle size={13} /> : <CircleHelp size={13} />}
          {loading ? "Checking" : result ? ("error" in result ? "Needs attention" : "Available") : "Not checked"}
        </span>
      </header>
      <div className="provider-tile-copy">
        <span className="eyebrow">{provider === "ollama" ? "LOCAL · CONNECTION CHECK ONLY" : "AVAILABLE FOR AI AGENTS"}</span>
        <h2>{title}</h2><p>{help}</p>
      </div>
      <div className="provider-actions">
        <button type="button" className="provider-check" onClick={check} disabled={loading}>
          <PlugZap size={15} /> {loading ? "Checking…" : "Check connection"}
        </button>
      {(provider === "claude" || provider === "copilot") && (
          <button className="provider-test" type="button" onClick={sendTest}>Test prompt <ArrowUpRight size={14} /></button>
      )}
        {provider === "gemini" && <Link className="provider-test" href="/settings">Manage key <ArrowUpRight size={14} /></Link>}
      </div>
      {test && <p className="provider-result" role="status">{test}</p>}
      {result && ("error" in result
        ? <p className="provider-result is-error" role="alert">{result.error}</p>
        : <div className="provider-result" role="status"><small>AVAILABLE MODELS</small>
          {result.models.length ? <div className="provider-models">{result.models.map((model) => <span key={model}>{model}</span>)}</div> : <p>Connected; no models were returned.</p>}</div>)}
    </article>
  );
}
