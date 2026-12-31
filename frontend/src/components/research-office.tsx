"use client";

import { Check, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Desk, type AgentLook, type AgentState } from "@/components/ai-office";

const TEAM: AgentLook[] = [
  { id: "scout", name: "Sasha", role: "Scout", shirt: "#587b99", hair: "#8a5a3b", skin: "#f5d0b0" },
  { id: "strategist", name: "Vince", role: "Strategist", shirt: "#b0604a", hair: "#222222", skin: "#f5d0b0" },
  { id: "risk", name: "Rhea", role: "Risk manager", shirt: "#4d8069", hair: "#1f1f26", skin: "#d9a67e" },
  { id: "trader", name: "Toby", role: "Trader", shirt: "#c08a2e", hair: "#3d2a1c", skin: "#e8b995" },
  { id: "reviewer", name: "Rafa", role: "Reviewer", shirt: "#71619d", hair: "#d8d8e0", skin: "#f1c9a5" },
];
const NAMES: Record<string, string> = Object.fromEntries(TEAM.map((a) => [a.id, a.name]));
type Step = { agent: string; to: string; task: string; say: string; at: number };

function steps(withGoal: boolean, days: number, coins: string[], analysisLeverages: number[]): Step[] {
  const which = coins.length ? coins.join(", ") : "the 5 most-traded futures coins";
  return [
    { agent: "scout", to: "strategist", at: 0, task: "Fetching price history", say: `Pulling ~1000 daily candles for ${which} from CoinDCX.` },
    { agent: "strategist", to: "risk", at: 2500, task: "Replaying strategies", say: `Testing the standard limits and separate ${analysisLeverages.map((n) => `${n}x`).join(", ")} historical sensitivities over past ${days}-day windows.` },
    { agent: "risk", to: "strategist", at: 6000, task: "Checking the bad cases", say: "Counting windows that lost half or more, and liquidations bar by bar." },
    { agent: "reviewer", to: "risk", at: 10000, task: "Cutting the hype", say: "Halving the best hit rates: picking the best of many back-tests flatters them." },
    { agent: "trader", to: "scout", at: 14000, task: "Reading today's signals", say: "Checking what each coin's best strategy holds today, and whether the trend agrees." },
    withGoal
      ? { agent: "strategist", to: "reviewer", at: 18000, task: "Rating the goal", say: "Comparing your target with what history actually reached, plus more time or money options." }
      : { agent: "strategist", to: "reviewer", at: 18000, task: "Writing the outlook", say: "Summing up the market stance and the call for each coin." },
  ];
}

export function ResearchOffice({ withGoal, days, coins, analysisLeverages, complete }: {
  withGoal: boolean; days: number; coins: string[]; analysisLeverages: number[]; complete: boolean;
}) {
  const [plan] = useState(() => steps(withGoal, days, coins, analysisLeverages));
  const [elapsed, setElapsed] = useState(0);
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    if (complete) return;
    box.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    const t0 = Date.now();
    const timer = setInterval(() => setElapsed(Date.now() - t0), 250);
    return () => clearInterval(timer);
  }, [complete]);

  const current = plan.reduce((idx, s, i) => (elapsed >= s.at ? i : idx), 0);
  const line = plan[current];
  const stateOf = (id: string): { state: AgentState; task: string } => {
    if (complete) return { state: "done", task: "Research complete" };
    if (line.agent === id) return { state: "working", task: line.task };
    const done = plan.slice(0, current).some((s) => s.agent === id);
    return done ? { state: "done", task: "Done" } : { state: "idle", task: "" };
  };

  return (
    <section ref={box} className="surface-card research-office" aria-label="The research team at work" aria-live="polite">
      <div className="card-heading">
        <div><span className="eyebrow">THE AI OFFICE · {complete ? "COMPLETE" : "RESEARCHING"}</span><h2>{complete ? "Your research is ready" : "Your team is working on it"}</h2></div>
        <span className="quiet-badge">{complete ? "Complete" : `${(elapsed / 1000).toFixed(0)}s`}</span>
      </div>
      <div className="office-layout">
        <div className="office-floor" aria-label="Research office">
          <div className="office-row office-row-boss">
            <Desk a={TEAM[1]} st={stateOf(TEAM[1].id)} names={NAMES} speaking={!complete && line.agent === TEAM[1].id}
              listening={!complete && line.to === TEAM[1].id} bubble={!complete && line.agent === TEAM[1].id ? { to_agent: line.to, text: line.say } : null} walk={null} deskRef={() => {}} />
          </div>
          {[[TEAM[0], TEAM[2]], [TEAM[3], TEAM[4]]].map((group) => <div className="office-row" key={group[0].id} style={{ gridTemplateColumns: "repeat(2, minmax(0, 1fr))" }}>
            {group.map((a) => <Desk key={a.id} a={a} st={stateOf(a.id)} names={NAMES}
              speaking={!complete && line.agent === a.id} listening={!complete && line.to === a.id}
              bubble={!complete && line.agent === a.id ? { to_agent: line.to, text: line.say } : null} walk={null} deskRef={() => {}} />)}
          </div>)}
        </div>
        <ol className="r3d-steps office-chat">
          {plan.map((s, i) => (
            <li key={s.task} className={complete || i < current ? "done" : i === current ? "now" : ""}>
              <span className="r3d-icon">{complete || i < current ? <Check size={13} /> : i === current ? <Loader2 size={13} className="spin" /> : i + 1}</span>
              <div><b>{NAMES[s.agent]} · {s.task}</b><small>{s.say}</small></div>
            </li>
          ))}
        </ol>
      </div>
      <p className="options-foot">Code performs this research without AI tokens. The office illustrates the pipeline; its timed steps are not live agent activity.</p>
    </section>
  );
}
