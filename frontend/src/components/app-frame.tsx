"use client";

import {
  Activity, BarChart3, Bot, BriefcaseBusiness, Cpu, FileText, FlaskConical, Gauge, Layers3, LineChart,
  Menu, PlusCircle, Radar, ShieldCheck, UserRound, Wallet, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { SignOutButton } from "@/components/sign-out-button";
import { ThemeToggle } from "@/components/theme-toggle";
import { TelemetryProvider, useTelemetry } from "@/components/telemetry-context";

type Item = { href: string; label: string; icon: LucideIcon; match?: (p: string) => boolean };
const GROUPS: Array<{ label: string; items: Item[] }> = [
  { label: "TRADING", items: [
    { href: "/", label: "Overview", icon: Gauge, match: (p) => p === "/" },
    { href: "/runs", label: "Trading runs", icon: LineChart, match: (p) => p === "/runs" || p.startsWith("/session/") },
    { href: "/runs/new", label: "New run", icon: PlusCircle },
    { href: "/paper", label: "Practice account", icon: BriefcaseBusiness },
    { href: "/live", label: "Trade desk (real)", icon: Activity },
  ] },
  { label: "INSIGHT", items: [
    { href: "/research", label: "AI research office", icon: Radar },
    { href: "/account", label: "Account review", icon: Wallet, match: (p) => p.startsWith("/account") || p.startsWith("/options") },
    { href: "/strategies", label: "Strategy lab", icon: FlaskConical },
    { href: "/trading", label: "Draft proposals", icon: FileText },
  ] },
  { label: "SYSTEM", items: [
    { href: "/monitor", label: "Live monitor", icon: Cpu },
    { href: "/agents", label: "Agent files", icon: Bot },
    { href: "/providers", label: "AI providers", icon: BarChart3 },
    { href: "/settings", label: "Settings", icon: UserRound },
  ] },
];
const TITLES: Array<[RegExp, string]> = [
  [/^\/$/, "Overview"], [/^\/runs\/new/, "New run"], [/^\/runs/, "Trading runs"], [/^\/session\//, "Run detail"],
  [/^\/paper/, "Practice account"], [/^\/live/, "Trade desk"], [/^\/research/, "AI research office"], [/^\/account/, "Account review"],
  [/^\/strategies/, "Strategy lab"], [/^\/options/, "Trade journal"], [/^\/trading/, "Draft proposals"], [/^\/monitor/, "Live monitor"],
  [/^\/agents/, "Agent files"], [/^\/providers/, "AI providers"], [/^\/settings/, "Settings"],
];

const compact = (n: number) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(n);

function UsagePill() {
  const { snap, error } = useTelemetry();
  const pulse = snap?.saved_usage && {
    tokens: snap.saved_usage.input_tokens + snap.saved_usage.output_tokens,
    cost: snap.saved_usage.cost_usd,
  };
  return (
    <Link href="/monitor" className="usage-pill" title={error ?? "Reported AI costs exclude Gemini charges. Click for the live monitor."}>
      <span className="usage-dot" aria-hidden="true" />
      <span><b>{pulse ? compact(pulse.tokens) : "\u2014"}</b> tokens</span>
      <span className="usage-sep" aria-hidden="true" />
      <span><b>${pulse ? pulse.cost.toFixed(2) : "\u2014"}</b> AI</span>
    </Link>
  );
}

export function AppFrame({ email, children }: { email: string | null; children: React.ReactNode }) {
  const pathname = usePathname() ?? "/";
  const [open, setOpen] = useState(false);
  if (pathname === "/login" || !email) return <>{children}</>;
  const title = TITLES.find(([re]) => re.test(pathname))?.[1] ?? "Workspace";
  const isActive = (item: Item) => item.match ? item.match(pathname) : pathname === item.href || pathname.startsWith(`${item.href}/`);

  return (
    <TelemetryProvider><div className={`app-shell ${open ? "nav-open" : ""}`}>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="sidebar-top">
          <Link className="brand" href="/" aria-label="GammaHive overview">
            <span className="brand-mark"><Layers3 size={19} strokeWidth={2.2} /></span>
            <span className="brand-copy"><strong>GammaHive</strong><small>AI trading desk</small></span>
          </Link>
          <button type="button" className="sidebar-close" aria-label="Close menu" onClick={() => setOpen(false)}><X size={18} /></button>
        </div>
        <nav aria-label="Main navigation" className="sidebar-nav">
          {GROUPS.map((g) => (
            <div className="sidebar-section" key={g.label}>
              <span className="sidebar-label">{g.label}</span>
              <div className="nav-list">
                {g.items.map((item) => {
                  const active = isActive(item);
                  return (
                    <Link key={item.href} href={item.href} onClick={() => setOpen(false)} aria-current={active ? "page" : undefined} className={`nav-item ${active ? "active" : ""}`}>
                      <item.icon size={17} strokeWidth={1.8} /><span>{item.label}</span>{active && <span className="nav-indicator" />}
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        <section aria-label="Trading safety" className="safety-card">
          <div className="safety-card-icon"><ShieldCheck size={17} /></div>
          <span className="safety-eyebrow">ALWAYS IN CONTROL</span>
          <strong>You approve every real order</strong>
          <p>Practice runs use simulated money. Real-account runs only propose tickets.</p>
          <div className="safety-status"><span /> Auto-sending disabled</div>
        </section>
      </aside>
      <button type="button" className="sidebar-scrim" aria-label="Close menu" onClick={() => setOpen(false)} />

      <div className="workspace">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="sidebar-open" aria-label="Open menu" onClick={() => setOpen(true)}><Menu size={18} /></button>
            <div className="breadcrumbs"><span>GammaHive</span><span aria-hidden="true" className="breadcrumb-divider">/</span><strong>{title}</strong></div>
          </div>
          <div className="topbar-actions">
            <UsagePill />
            <ThemeToggle />
            <Link href="/settings" className="account-chip" aria-label="Account settings">
              <span aria-hidden="true" className="account-avatar">{email.slice(0, 1).toUpperCase()}</span>
              <span className="account-details"><strong>Personal workspace</strong><small>{email}</small></span>
            </Link>
            <SignOutButton />
          </div>
        </header>
        <main className="main-content"><div className="page-enter">{children}</div></main>
      </div>
    </div></TelemetryProvider>
  );
}
