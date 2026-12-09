import type { Scores } from "../api";

// Scores come from the 4 LLM judges, each 0..1. For hallucination risk, LOWER is better.
const LABELS: { key: keyof Scores; label: string; lowerIsBetter?: boolean }[] = [
  { key: "relevance", label: "Relevance" },
  { key: "completeness", label: "Completeness" },
  { key: "overall_quality", label: "Quality" },
  { key: "hallucination_risk", label: "Hallucination risk", lowerIsBetter: true },
];

export function ScoreGauges({ scores }: { scores: Scores | null }) {
  if (!scores) return <p className="text-sm text-slate-500">Scoring report…</p>;
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {LABELS.map(({ key, label, lowerIsBetter }) => {
        const value = scores[key] ?? 0;
        const goodness = lowerIsBetter ? 1 - value : value;
        const color = goodness >= 0.7 ? "bg-emerald-500" : goodness >= 0.4 ? "bg-amber-500" : "bg-rose-500";
        return (
          <div key={key} className="rounded-lg border border-slate-800 bg-slate-900 p-3">
            <div className="text-xs text-slate-400">{label}</div>
            <div className="text-xl font-semibold">{Math.round(value * 10)}/10</div>
            <div className="mt-2 h-1.5 rounded bg-slate-800">
              <div className={`h-1.5 rounded ${color}`} style={{ width: `${value * 100}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
