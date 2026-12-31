"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

type Execution = {
  id: string;
  exchange: string;
  instrument: string;
  underlying: string;
  option_type: string;
  side: string;
  strike: string;
  expiry: string;
  premium: string;
  quantity: string;
  multiplier: string;
  fees: string;
  quote_currency: string;
  fee_currency: string;
  executed_at: string;
  recorded_at: string;
  source: string;
};
type ExecutionFields = Omit<Execution, "id" | "recorded_at" | "source">;
const CSV_FIELDS = [
  "exchange", "instrument", "underlying", "option_type", "side", "strike", "expiry",
  "premium", "quantity", "multiplier", "fees", "quote_currency", "fee_currency", "executed_at",
] as const;

function isExecutionFields(value: unknown): value is ExecutionFields {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return CSV_FIELDS.every((key) => typeof record[key] === "string");
}

function isExecution(value: unknown): value is Execution {
  return isExecutionFields(value) && "id" in value && typeof value.id === "string" &&
    "recorded_at" in value && typeof value.recorded_at === "string" &&
    "source" in value && typeof value.source === "string";
}

function errorMessage(data: unknown, fallback: string): string {
  return typeof data === "object" && data !== null && "error" in data && typeof data.error === "string"
    ? data.error : fallback;
}

export function ManualExecutions() {
  const [records, setRecords] = useState<Execution[] | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [importRows, setImportRows] = useState<ExecutionFields[] | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [importMessage, setImportMessage] = useState<string | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  async function previewFile(file: File | undefined) {
    setImportRows(null);
    setImportError(null);
    setImportMessage(null);
    setConfirmed(false);
    if (!file) return;
    if (file.size > 128_000) {
      setImportError("File must be at most 128 KB.");
      return;
    }
    const isXlsx = file.name.toLowerCase().endsWith(".xlsx");
    if (!isXlsx && !file.name.toLowerCase().endsWith(".csv")) {
      setImportError("Select a CSV or XLSX file.");
      return;
    }
    setImportBusy(true);
    try {
      const bytes = await file.arrayBuffer();
      const payload = isXlsx
        ? { action: "preview_xlsx", data: { xlsx_base64: btoa(Array.from(new Uint8Array(bytes), (byte) => String.fromCharCode(byte)).join("")) } }
        : { action: "preview", data: { csv_text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) } };
      const response = await fetch("/api/manual-executions/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data: unknown = await response.json();
      if (response.ok && typeof data === "object" && data !== null && "rows" in data &&
        Array.isArray(data.rows) && data.rows.length > 0 && data.rows.every(isExecutionFields)) {
        setImportRows(data.rows);
      } else {
        setImportError(errorMessage(data, "Could not preview the file."));
      }
    } catch {
      setImportError("Could not read or preview the file.");
    } finally {
      setImportBusy(false);
    }
  }

  async function importExecutions() {
    if (!importRows || !confirmed) return;
    setImportError(null);
    setImportMessage(null);
    setImportBusy(true);
    try {
      const response = await fetch("/api/manual-executions/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "import", data: { rows: importRows, confirmed_executed: true } }),
      });
      const data: unknown = await response.json();
      if (!response.ok) {
        const detail = errorMessage(data, "Could not import records.");
        setImportError(response.status >= 500 ? `${detail} Outcome may be unknown; check history before retrying.` : detail);
      } else if (Array.isArray(data) && data.length === importRows.length && data.every(isExecution)) {
        setImportRows(null);
        setConfirmed(false);
        setImportMessage(`Imported ${data.length} user-reported records.`);
        await refresh();
      } else {
        setImportError("Unexpected response; check history before retrying.");
      }
    } catch {
      setImportError("Import outcome is unknown; check history before retrying.");
    } finally {
      setImportBusy(false);
    }
  }

  const refresh = useCallback(async () => {
    setHistoryError(null);
    try {
      const response = await fetch("/api/manual-executions", { cache: "no-store" });
      const data: unknown = await response.json();
      if (!response.ok) {
        setRecords(null);
        setHistoryError(errorMessage(data, "Execution history is unavailable."));
      } else if (Array.isArray(data) && data.every(isExecution)) {
        setRecords(data);
      } else {
        setRecords(null);
        setHistoryError("Execution history returned an unexpected response.");
      }
    } catch {
      setRecords(null);
      setHistoryError("Execution history is unavailable.");
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);
    setMessage(null);
    const element = event.currentTarget;
    const form = new FormData(element);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const expiry = new Date(text("expiry"));
    const executedAt = new Date(text("executed_at"));
    if (!Number.isFinite(expiry.getTime()) || !Number.isFinite(executedAt.getTime())) {
      setSubmitError("Enter valid expiry and execution times.");
      return;
    }
    const input = {
      exchange: text("exchange"), instrument: text("instrument"), underlying: text("underlying"),
      option_type: text("option_type"), side: text("side"), strike: text("strike"),
      expiry: expiry.toISOString(), premium: text("premium"), quantity: text("quantity"),
      multiplier: text("multiplier"), fees: text("fees"), quote_currency: text("quote_currency"),
      fee_currency: text("fee_currency"), executed_at: executedAt.toISOString(),
      confirmed_executed: form.get("confirmed_executed") === "on",
    };
    setSaving(true);
    try {
      const response = await fetch("/api/manual-executions", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
      });
      const data: unknown = await response.json();
      if (!response.ok) {
        const detail = errorMessage(data, "Could not save the record.");
        setSubmitError(response.status >= 500
          ? `${detail} The save outcome may be unknown; refresh history before retrying.`
          : detail);
      } else if (isExecution(data)) {
        element.reset();
        setMessage("Execution record saved. It is user-reported and unverified.");
        await refresh();
      } else {
        setSubmitError("Unexpected response; refresh history before retrying.");
      }
    } catch {
      setSubmitError("The save outcome is unknown; refresh history before retrying.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="surface-card research-panel">
      <span className="eyebrow">MANUAL EXECUTION RECORDS</span>
      <h2>Record an already executed trade</h2>
      <p>These records are user-reported and unverified. They do not place orders, approve risk,
        create positions, or link to a proposal. Check history before retrying to avoid duplicate records.</p>
      <form className="options-form" onSubmit={submit}>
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
        <label>Execution time (local time)<input type="datetime-local" name="executed_at" required /></label>
        <label>Premium per underlying unit<input name="premium" inputMode="decimal" required /></label>
        <label>Quantity<input name="quantity" inputMode="decimal" required /></label>
        <label>Underlying units per contract<input name="multiplier" inputMode="decimal" required /></label>
        <label>Fees<input name="fees" inputMode="decimal" required /></label>
        <label>Quote currency<input name="quote_currency" maxLength={20} required /></label>
        <label>Fee currency<input name="fee_currency" maxLength={20} required /></label>
        <label className="options-confirm"><input type="checkbox" name="confirmed_executed" required />
          I confirm this trade has already been executed outside GammaHive.</label>
        <div className="research-controls"><button type="submit" disabled={saving}>{saving ? "Saving…" : "Save record"}</button></div>
      </form>
      {submitError && <p className="research-error" role="alert">{submitError}</p>}
      {message && <p aria-live="polite">{message}</p>}
      <div className="research-result">
        <h3>Import executed trades from CSV or XLSX</h3>
        <p>Use a UTF-8 CSV or a single-sheet XLSX in GammaHive&apos;s format, not an unmodified exchange export. Include all headers:
          {" "}<code>{CSV_FIELDS.join(",")}</code>. Times must include a UTC offset, for example
          {" "}<code>2026-01-01T10:00:00Z</code>. Up to 100 records; maximum 128 KB.</p>
        <p>XLSX timestamps must be text; formulas and macros are rejected. Spreadsheet numeric cells may
          already be rounded: use text cells for exact decimal values.</p>
        <p>Records are unverified and imported atomically. Exact repeated batches are rejected, but duplicates
          across different batches or manual entries are not detected. Check all rows and existing records before
          confirming. History shows only 50 records.</p>
        <label>CSV or XLSX file<input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" disabled={importBusy}
          onChange={(event) => void previewFile(event.target.files?.[0])} /></label>
        {importError && <p className="research-error" role="alert">{importError}</p>}
        {importMessage && <p aria-live="polite">{importMessage}</p>}
        {importRows && <>
          <p>Preview: {importRows.length} records. Check every field and all duplicates before importing.</p>
          <div style={{ overflowX: "auto", maxHeight: "24rem" }}>
            <table><thead><tr>{CSV_FIELDS.map((field) => <th key={field}>{field}</th>)}</tr></thead>
              <tbody>{importRows.map((row, index) => <tr key={index}>
                {CSV_FIELDS.map((field) => <td key={field}>{row[field]}</td>)}
              </tr>)}</tbody>
            </table>
          </div>
          <label><input type="checkbox" checked={confirmed} disabled={importBusy}
            onChange={(event) => setConfirmed(event.target.checked)} />
            I reviewed all rows, checked for duplicates, and confirm these trades were already executed.</label>
          <div><button type="button" disabled={!confirmed || importBusy} onClick={() => void importExecutions()}>
            {importBusy ? "Importing…" : "Import confirmed records"}
          </button></div>
        </>}
      </div>
      <h3>Recent user-reported records</h3>
      <p>Showing up to 50 records, newest execution first. Times are UTC.</p>
      <button type="button" onClick={() => void refresh()}>Refresh history</button>
      {historyError && <p className="research-error" role="alert">{historyError}</p>}
      {records?.length === 0 && !historyError && <p>No execution records yet.</p>}
      {records?.map((record) => <div className="research-result" key={record.id}>
        <strong>{record.exchange} · {record.instrument} · {record.side} {record.option_type}</strong>
        <p>Underlying: {record.underlying} · Strike: {record.strike} {record.quote_currency} · Expiry: {record.expiry}</p>
        <p>Premium: {record.premium} {record.quote_currency} per unit · Quantity: {record.quantity} · Multiplier: {record.multiplier}</p>
        <p>Fees: {record.fees} {record.fee_currency} · Executed: {record.executed_at} · Recorded: {record.recorded_at}</p>
      </div>)}
    </section>
  );
}
