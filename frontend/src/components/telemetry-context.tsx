"use client";

import { createContext, useContext, useEffect, useState } from "react";

type Totals = Record<string, number>;
export type Snapshot = {
  saved_usage: Totals | null;
};

const TelemetryContext = createContext<{ snap: Snapshot | null; error: string | null }>({ snap: null, error: null });
export const useTelemetry = () => useContext(TelemetryContext);

export function TelemetryProvider({ children }: { children: React.ReactNode }) {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const load = async () => {
      if (!active || document.hidden || inFlight) return;
      inFlight = true;
      try {
        const res = await fetch("/api/team/telemetry", { cache: "no-store", signal: controller.signal });
        if (!res.ok) throw new Error("Telemetry is unavailable.");
        const data = await res.json() as Snapshot;
        if (active) { setSnap(data); setError(null); }
      } catch {
        if (active) setError("Telemetry is unavailable.");
      } finally {
        inFlight = false;
        if (active && !document.hidden) timer = setTimeout(load, 10_000);
      }
    };
    const visibility = () => {
      if (timer) clearTimeout(timer);
      if (!document.hidden) void load();
    };
    document.addEventListener("visibilitychange", visibility);
    void load();
    return () => {
      active = false;
      controller.abort();
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  return <TelemetryContext.Provider value={{ snap, error }}>{children}</TelemetryContext.Provider>;
}
