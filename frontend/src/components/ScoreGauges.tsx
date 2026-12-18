import type { Scores } from "../api";

// Scores come from the 4 LLM judges, each 0..1. For hallucination risk, LOWER is better.
const LABELS: { key: keyof Scores; label: string; lowerIsBetter?: boolean }[] = [
  { key: "relevance", label: "Relevance" },
  { key: "completeness", label: "Completeness" },
  { key: "overall_quality", label: "Quality" },
  { key: "hallucination_risk", label: "Hallucination risk", lowerIsBetter: true },
];

export function ScoreGauges({ scores }: { scores: Scores | null }) {
  if (!scores) return <p className="text-sm text-slate-400">Scoring the report…</p>;

  return (
    <div className="space-y-2.5">
      {LABELS.map(({ key, label, lowerIsBetter }) => {
        const value = scores[key] ?? 0;
        const goodness = lowerIsBetter ? 1 - value : value;
        const color = goodness >= 0.7 ? "bg-emerald-500" : goodness >= 0.4 ? "bg-amber-500" : "bg-rose-500";
        return (
          <div key={key}>
            <div className="mb-1 flex items-baseline justify-between gap-2 text-xs">
              <span className="text-slate-500">{label}</span>
              <span className="font-semibold text-slate-800">{Math.round(value * 10)}/10</span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
              <div className={`h-full rounded-full ${color}`} style={{ width: `${value * 100}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
