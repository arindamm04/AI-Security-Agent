import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Report } from "../api";
import { ReportView } from "../components/ReportView";
import { ScoreGauges } from "../components/ScoreGauges";
import { DiffView } from "../components/DiffView";

export function ReportDetailPage() {
  const { id = "" } = useParams();
  const [data, setData] = useState<{ current: Report; previous: Report | null } | null>(null);
  const [showDiff, setShowDiff] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    api.compare(id).then(setData).catch((e) => setError(e.message));
  }, [id]);

  if (error) return <p className="text-rose-400">{error}</p>;
  if (!data) return <p className="text-slate-500">Loading…</p>;
  const { current, previous } = data;

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <h1 className="text-2xl font-semibold">{current.topic}</h1>
        <button className="shrink-0 text-sm text-slate-400 hover:text-rose-400"
                onClick={async () => {
                  if (!confirm("Delete this report?")) return;
                  await api.deleteReport(current.id);
                  navigate("/reports");
                }}>Delete</button>
      </div>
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
