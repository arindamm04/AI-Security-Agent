import type { ReactNode } from "react";
import type { ProgressEvent } from "../api";

// The five agents, shown as blocks that light up from the live SSE events.
const STEPS = [
  { stage: "plan", label: "Plan", hint: "Split the topic into questions" },
  { stage: "search", label: "Search", hint: "Find and rank web sources" },
  { stage: "summarize", label: "Summarize", hint: "Pull out the key facts" },
  { stage: "write", label: "Write", hint: "Draft with [n] citations" },
  { stage: "verify", label: "Verify", hint: "Critic checks the report" },
];

type State = "pending" | "running" | "done";

const BLOCK: Record<State, string> = {
  pending: "border-slate-200 bg-white text-slate-400",
  running: "border-indigo-300 bg-indigo-50 text-indigo-800 shadow-sm",
  done: "border-emerald-200 bg-emerald-50 text-emerald-800",
};

const BADGE: Record<State, string> = {
  pending: "bg-slate-100 text-slate-400",
  running: "animate-pulse bg-indigo-600 text-white",
  done: "bg-emerald-600 text-white",
};

export function ProgressTimeline({ events }: { events: ProgressEvent[] }) {
  const cached = events.find((e) => e.stage === "cache");
  const stopped = events.find((e) => e.stage === "cancelled" || e.stage === "error");
  const finished = events.some((e) => e.stage === "done");

  const stateOf = (stage: string): { state: State; detail: string } => {
    const mine = events.filter((e) => e.stage === stage);
    if (mine.length === 0) return { state: "pending", detail: "" };
    const last = mine[mine.length - 1];
    return { state: last.status === "done" ? "done" : "running", detail: last.detail };
  };

  return (
    <div className="space-y-1.5">
      {cached && <Note tone="emerald">Served from cache{cached.detail ? ` — ${cached.detail}` : ""}</Note>}
      {stopped && (
        <Note tone="rose">{stopped.stage === "cancelled" ? "Cancelled" : `Failed: ${stopped.detail}`}</Note>
      )}

      {STEPS.map(({ stage, label, hint }, i) => {
        const { state, detail } = stateOf(stage);
        return (
          <div key={stage} className={`flex items-start gap-2.5 rounded-lg border px-3 py-2 transition ${BLOCK[state]}`}>
            <span
              className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md
                          text-[11px] font-bold ${BADGE[state]}`}
            >
              {state === "done" ? "✓" : i + 1}
            </span>
            <span className="min-w-0">
              <span className="block text-sm leading-tight font-medium">{label}</span>
              <span className="block truncate text-[11px] opacity-70">{detail || hint}</span>
            </span>
          </div>
        );
      })}

      {finished && !stopped && <Note tone="emerald">Report ready</Note>}
    </div>
  );
}

function Note({ tone, children }: { tone: "emerald" | "rose"; children: ReactNode }) {
  const cls =
    tone === "emerald" ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700";
  return <div className={`rounded-lg border px-3 py-2 text-xs font-medium ${cls}`}>{children}</div>;
}
