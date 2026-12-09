import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, downloadPdf } from "../api";
import { useResearchJob } from "../hooks/useResearchJob";
import { ProgressTimeline } from "../components/ProgressTimeline";
import { ReportView } from "../components/ReportView";
import { ScoreGauges } from "../components/ScoreGauges";

export function ResearchPage() {
  const [topic, setTopic] = useState("");
  const { jobId, events, result, scores, error, running, start } = useResearchJob();
  const [cost, setCost] = useState<{ usd: number; input_tokens: number; output_tokens: number } | null>(null);

  // Phase 6: show what this report cost once it is finished
  useEffect(() => {
    setCost(null);
    if (result?.status === "done" && jobId) api.cost(jobId).then(setCost).catch(() => {});
  }, [result, jobId]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (topic.trim()) start(topic.trim());
  };

  return (
    <div className="space-y-6">
      <form onSubmit={submit} className="flex gap-2">
        <input
          className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-4 py-3 outline-none focus:border-sky-500"
          placeholder="What should I research? e.g. AI chip market 2026"
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          maxLength={500}
        />
        <button
          disabled={running || !topic.trim()}
          className="rounded-lg bg-sky-600 px-5 font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {running ? "Researching…" : "Start research"}
        </button>
      </form>

      {events.length > 0 && <ProgressTimeline events={events} />}
      {running && jobId && (
        <button className="text-sm text-slate-400 hover:text-rose-400" onClick={() => api.cancel(jobId)}>
          Cancel this job
        </button>
      )}
      {error && <p className="rounded-lg bg-rose-950 p-3 text-rose-300">{error}</p>}
      {result && (result.status === "error" || result.status === "blocked") && (
        <p className="rounded-lg bg-rose-950 p-3 text-rose-300">
          {result.status === "blocked" ? "Blocked by safety guardrail: " : "Error: "}{result.error}
        </p>
      )}

      {result?.status === "done" && jobId && (
        <div className="space-y-6">
          <ScoreGauges scores={scores} />
          <div className="flex gap-2">
            <button className="rounded border border-slate-700 px-3 py-1 text-sm hover:bg-slate-800"
                    onClick={() => downloadPdf(jobId)}>Download PDF</button>
            <Link className="rounded border border-slate-700 px-3 py-1 text-sm hover:bg-slate-800"
                  to={`/reports/${result.report_id}`}>Compare with previous</Link>
            {cost && (
              <span className="self-center text-xs text-slate-500">
                {cost.input_tokens + cost.output_tokens} tokens · ~${cost.usd.toFixed(3)}
              </span>
            )}
          </div>
          <ReportView report={result.report} sources={result.sources} />
        </div>
      )}
    </div>
  );
}
