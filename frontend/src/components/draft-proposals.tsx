"use client";

import { useRef, useState, type FormEvent } from "react";

type Check = { code: string; status: "pass" | "fail" | "unknown"; detail: string };
type Proposal = {
  id: string;
  status: "DRAFT" | "USER_CANCELLED";
  details: Record<string, string>;
  created_at: string;
  last_assessment: { result: { decision: "blocked" | "pass"; assessed_at: string; checks: Check[] } } | null;
};
type Settings = { limits: Record<string, string | number>; paused: boolean; updated_at: string };

const fields = [
  ["max_trade_loss", "Maximum loss per trade (quote currency)"],
  ["max_portfolio_exposure", "Maximum projected portfolio exposure (quote currency)"],
  ["max_daily_loss", "Daily loss stop (quote currency)"],
  ["max_positions", "Maximum projected positions"],
  ["max_concentration", "Maximum concentration (fraction 0–1)"],
  ["max_leverage", "Maximum leverage"],
  ["max_correlated_exposure", "Maximum correlated exposure (quote currency)"],
  ["min_liquidity", "Minimum executable liquidity (quote currency)"],
  ["max_spread", "Maximum spread (fraction 0–1)"],
  ["min_reward_risk", "Minimum reward/risk ratio"],
  ["max_data_age_seconds", "Maximum market data age (seconds)"],
] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isSettings(value: unknown): value is Settings {
  return isRecord(value) && typeof value.paused === "boolean" && typeof value.updated_at === "string" &&
    isRecord(value.limits) && typeof value.limits.currency === "string" &&
    fields.every(([name]) => typeof (value.limits as Record<string, unknown>)[name] ===
      (name === "max_positions" || name === "max_data_age_seconds" ? "number" : "string"));
}

function isProposal(value: unknown): value is Proposal {
  if (!isRecord(value) || typeof value.id !== "string" || typeof value.created_at !== "string" ||
    (value.status !== "DRAFT" && value.status !== "USER_CANCELLED") || !isRecord(value.details)) return false;
  const details = value.details;
  if (!["exchange", "instrument", "underlying", "option_type", "side", "strike", "expiry", "quantity",
    "multiplier", "estimated_premium", "quote_currency", "rationale"].every((key) => typeof details[key] === "string")) {
    return false;
  }
  if (value.last_assessment === null) return true;
  if (!isRecord(value.last_assessment) || !isRecord(value.last_assessment.result)) return false;
  const result = value.last_assessment.result;
  return (result.decision === "blocked" || result.decision === "pass") && typeof result.assessed_at === "string" &&
    Array.isArray(result.checks) && result.checks.every((item: unknown) =>
      isRecord(item) && typeof item.code === "string" && typeof item.detail === "string" &&
      (item.status === "pass" || item.status === "fail" || item.status === "unknown"));
}

function message(value: unknown, fallback: string): string {
  return isRecord(value) && typeof value.error === "string" ? value.error : fallback;
}

function setFormValue(form: HTMLFormElement, name: string, value: string | number | boolean) {
  const input = form.elements.namedItem(name);
  if (input instanceof HTMLInputElement || input instanceof HTMLSelectElement) input.value = String(value);
}

export function DraftProposals() {
  const settingsForm = useRef<HTMLFormElement>(null);
  const [settingsTime, setSettingsTime] = useState<string | null>(null);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [proposals, setProposals] = useState<Proposal[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function loadSettings() {
    setSettingsError(null);
    setSettingsBusy(true);
    try {
      const response = await fetch("/api/trading?view=settings", { cache: "no-store" });
      const data: unknown = await response.json();
      if (!response.ok) {
        setSettingsError(message(data, "Risk settings are unavailable."));
      } else if (data === null) {
        setSettingsTime(null);
        setSettingsError("No risk settings are saved.");
      } else if (isSettings(data) && settingsForm.current) {
        for (const [name, value] of Object.entries(data.limits)) setFormValue(settingsForm.current, name, value);
        setFormValue(settingsForm.current, "paused", data.paused);
        setSettingsTime(data.updated_at);
      } else {
        setSettingsError("Risk settings returned an unexpected response.");
      }
    } catch {
      setSettingsError("Risk settings are unavailable.");
    } finally {
      setSettingsBusy(false);
    }
  }

  async function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSettingsError(null);
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const limits = Object.fromEntries(fields.map(([name]) => [
      name, name === "max_positions" || name === "max_data_age_seconds" ? Number(text(name)) : text(name),
    ]));
    limits.currency = text("currency");
    setSettingsBusy(true);
    try {
      const response = await fetch("/api/trading", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "settings", payload: { limits, paused: text("paused") === "true" } }),
      });
      const data: unknown = await response.json();
      if (response.ok && isSettings(data)) {
        setSettingsTime(data.updated_at);
      } else {
        const detail = message(data, "Risk settings could not be saved.");
        setSettingsError(response.ok || response.status >= 500 ? `${detail} Reload settings before retrying.` : detail);
      }
    } catch {
      setSettingsError("Save outcome is unknown. Reload settings before retrying.");
    } finally {
      setSettingsBusy(false);
    }
  }

  async function refreshProposals() {
    setError(null);
    try {
      const response = await fetch("/api/trading?view=proposals", { cache: "no-store" });
      const data: unknown = await response.json();
      if (response.ok && Array.isArray(data) && data.every(isProposal)) {
        setProposals(data);
      } else {
        setProposals(null);
        setError(message(data, "Proposal drafts are unavailable."));
      }
    } catch {
      setProposals(null);
      setError("Proposal drafts are unavailable.");
    }
  }

  async function createDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const element = event.currentTarget;
    const form = new FormData(element);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const expiry = new Date(text("expiry"));
    if (!Number.isFinite(expiry.getTime())) {
      setError("Enter a valid expiry time.");
      return;
    }
    const payload = {
      exchange: text("exchange"), instrument: text("instrument"), underlying: text("underlying"),
      option_type: text("option_type"), side: text("side"), strike: text("strike"),
      expiry: expiry.toISOString(), quantity: text("quantity"), multiplier: text("multiplier"),
      estimated_premium: text("estimated_premium"), quote_currency: text("quote_currency"), rationale: text("rationale"),
    };
    setBusy(true);
    try {
      const response = await fetch("/api/trading", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "create", payload }),
      });
      const data: unknown = await response.json();
      if (response.ok && isProposal(data)) {
        element.reset();
        setNotice("Draft saved. No order has been placed or approved.");
        await refreshProposals();
      } else {
        const detail = message(data, "Draft could not be saved.");
        setError(response.ok || response.status >= 500 ? `${detail} Refresh drafts before retrying; the save outcome may be unknown.` : detail);
      }
    } catch {
      setError("Save outcome is unknown. Refresh drafts before retrying.");
    } finally {
      setBusy(false);
    }
  }

  async function act(id: string, action: "evaluate" | "cancel") {
    if (action === "cancel" && !window.confirm("Cancel this draft? This cannot be undone.")) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const response = await fetch("/api/trading", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, id }),
      });
      const data: unknown = await response.json();
      if (response.ok && isProposal(data)) {
        setNotice(action === "evaluate" ? "Risk check recorded. A blocked draft is not approved." : "Draft cancelled.");
        await refreshProposals();
      } else {
        const detail = message(data, "Draft action failed.");
        setError(response.ok || response.status >= 500 ? `${detail} Refresh drafts before retrying.` : detail);
      }
    } catch {
      setError("Action outcome is unknown. Refresh drafts before retrying.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="surface-card research-panel workspace-panel trading-workspace">
    <span className="eyebrow">TRADING WORKFLOW · DRAFTS ONLY</span>
    <h1>Proposal drafts and risk checks</h1>
    <p>Draft inputs are user-reported, not verified market data. Checks currently block every draft because verified
      contract, account, portfolio, liquidity and duplicate data are unavailable. Approval, execution and order placement
      are not implemented. Existing manual trade records remain independent.</p>

    <h2>Risk limits</h2>
    <p>Enter explicit limits in one quote currency. The pause flag blocks checks; automated trading is not enabled.</p>
    <form className="options-form" onSubmit={saveSettings} ref={settingsForm}>
      <label>Limit currency<input name="currency" maxLength={20} required /></label>
      {fields.map(([name, label]) => <label key={name}>{label}<input name={name}
        type={name === "max_positions" || name === "max_data_age_seconds" ? "number" : "text"}
        inputMode="decimal" min={name === "max_positions" || name === "max_data_age_seconds" ? 1 : undefined}
        step={name === "max_positions" || name === "max_data_age_seconds" ? 1 : undefined} required /></label>)}
      <label>Emergency pause<select name="paused" defaultValue="" required>
        <option value="" disabled>Select state</option><option value="true">Paused</option><option value="false">Not paused</option>
      </select></label>
      <div className="research-controls"><button type="submit" disabled={settingsBusy}>Save risk limits</button>
        <button type="button" disabled={settingsBusy} onClick={() => void loadSettings()}>Load saved limits</button></div>
    </form>
    {settingsTime && <p>Limits last saved: {settingsTime}</p>}
    {settingsError && <p className="research-error" role="alert">{settingsError}</p>}

    <h2>New options draft</h2>
    <p>Premium and contract terms are assumptions, not an exchange quote. Saving creates only a draft.</p>
    <form className="options-form" onSubmit={createDraft}>
      <label>Exchange<input name="exchange" maxLength={60} required /></label>
      <label>Contract identifier<input name="instrument" maxLength={80} required /></label>
      <label>Underlying<input name="underlying" maxLength={30} required /></label>
      <label>Option type<select name="option_type" defaultValue="" required>
        <option value="" disabled>Select type</option><option value="call">Call</option><option value="put">Put</option>
      </select></label>
      <label>Side<select name="side" defaultValue="" required>
        <option value="" disabled>Select side</option><option value="buy">Buy</option><option value="sell">Sell</option>
      </select></label>
      <label>Strike<input name="strike" inputMode="decimal" required /></label>
      <label>Expiry (local time)<input type="datetime-local" name="expiry" required /></label>
      <label>Quantity<input name="quantity" inputMode="decimal" required /></label>
      <label>Underlying units per contract<input name="multiplier" inputMode="decimal" required /></label>
      <label>Estimated premium per unit<input name="estimated_premium" inputMode="decimal" required /></label>
      <label>Quote currency<input name="quote_currency" maxLength={20} required /></label>
      <label>Rationale<textarea name="rationale" maxLength={2000} required /></label>
      <div className="research-controls"><button type="submit" disabled={busy}>Save draft</button></div>
    </form>
    <h2>Recent proposal drafts</h2>
    <p>Showing up to 50. Refresh before retrying an uncertain save to avoid duplicates.</p>
    <button type="button" disabled={busy} onClick={() => void refreshProposals()}>Refresh drafts</button>
    {error && <p className="research-error" role="alert">{error}</p>}
    {notice && <p aria-live="polite">{notice}</p>}
    {proposals?.length === 0 && <p>No drafts saved.</p>}
    {proposals?.map((proposal) => <div className="research-result" key={proposal.id}>
      <strong>{proposal.details.exchange} · {proposal.details.instrument} · {proposal.details.side} {proposal.details.option_type}</strong>
      <p>Status: {proposal.status === "DRAFT" ? "Draft — not approved" : "Cancelled"} · Created {proposal.created_at}</p>
      <p>Underlying {proposal.details.underlying} · Strike {proposal.details.strike} {proposal.details.quote_currency}
        {" · "}Expiry {proposal.details.expiry} · Quantity {proposal.details.quantity} · Multiplier {proposal.details.multiplier}</p>
      <p>Estimated premium {proposal.details.estimated_premium} {proposal.details.quote_currency} per unit.
        Rationale: {proposal.details.rationale}</p>
      {proposal.status === "DRAFT" && <div className="research-controls">
        <button type="button" disabled={busy} onClick={() => void act(proposal.id, "evaluate")}>Run risk check</button>
        <button type="button" disabled={busy} onClick={() => void act(proposal.id, "cancel")}>Cancel draft</button>
      </div>}
      {proposal.last_assessment && <div>
        <strong>Last risk check: {proposal.last_assessment.result.decision.toUpperCase()} · {proposal.last_assessment.result.assessed_at}</strong>
        <p>Checks are not an order or approval. Settings may have changed since this assessment.</p>
        <ul>{proposal.last_assessment.result.checks.map((check) =>
          <li key={check.code}>{check.code.replaceAll("_", " ")}: {check.status} — {check.detail}</li>)}</ul>
      </div>}
    </div>)}
  </section>;
}
