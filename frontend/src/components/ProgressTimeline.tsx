import type { ProgressEvent } from "../api";

const STEPS = [
  { stage: "plan", label: "Planning" },
  { stage: "search", label: "Searching the web" },
  { stage: "summarize", label: "Summarizing" },
  { stage: "write", label: "Writing" },
  { stage: "verify", label: "Verifying" },
  { stage: "done", label: "Done" },
];

// Shows each pipeline step as pending, running or finished, driven by the live SSE events.
export function ProgressTimeline({ events }: { events: ProgressEvent[] }) {
  const fromCache = events.find((e) => e.stage === "cache");
  const stateOf = (stage: string) => {
    const mine = events.filter((e) => e.stage === stage);
    if (mine.length === 0) return { state: "pending", detail: "" };
    const last = mine[mine.length - 1];
    return { state: last.status === "done" ? "done" : "running", detail: last.detail };
  };

  const stopped = events.find((e) => e.stage === "cancelled" || e.stage === "error");
  if (stopped) {
    return <p className="text-sm text-rose-400">{stopped.stage === "cancelled" ? "Cancelled." : `Failed: ${stopped.detail}`}</p>;
  }
  if (fromCache) {
    return <p className="text-sm text-emerald-400">⚡ {fromCache.detail}</p>;
  }
  return (
    <ol className="flex flex-wrap gap-2">
      {STEPS.map(({ stage, label }) => {
        const { state, detail } = stateOf(stage);
        const style =
          state === "done" ? "border-emerald-500 text-emerald-300"
          : state === "running" ? "border-sky-400 text-sky-300 animate-pulse"
          : "border-slate-700 text-slate-500";
        return (
          <li key={stage} className={`rounded-lg border px-3 py-2 text-sm ${style}`}>
            <div className="font-medium">{label}</div>
            {detail && <div className="text-xs opacity-80">{detail}</div>}
          </li>
        );
      })}
    </ol>
  );
}
