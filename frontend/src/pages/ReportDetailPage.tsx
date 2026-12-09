import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, type Report } from "../api";
import { ReportView } from "../components/ReportView";
import { ScoreGauges } from "../components/ScoreGauges";
import { DiffView } from "../components/DiffView";

export function ReportDetailPage() {
  const { id = "" } = useParams();
  const [data, setData] = useState<{ current: Report; previous: Report | null } | null>(null);
  const [showDiff, setShowDiff] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.compare(id).then(setData).catch((e) => setError(e.message));
  }, [id]);

  if (error) return <p className="text-rose-400">{error}</p>;
  if (!data) return <p className="text-slate-500">Loading…</p>;
  const { current, previous } = data;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">{current.topic}</h1>
      <ScoreGauges scores={current.scores} />
      {previous ? (
        <button className="rounded border border-slate-700 px-3 py-1 text-sm hover:bg-slate-800"
                onClick={() => setShowDiff((v) => !v)}>
          {showDiff ? "Hide changes" : `Show changes since ${new Date(previous.created_at).toLocaleDateString()}`}
        </button>
      ) : (
        <p className="text-sm text-slate-500">No earlier report on this exact topic to compare with.</p>
      )}
      {showDiff && previous && <DiffView oldText={previous.report} newText={current.report} />}
      <ReportView report={current.report} sources={current.sources} />
    </div>
  );
}
