import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Report } from "../api";
import { DiffView } from "../components/DiffView";
import { PropertiesPanel } from "../components/PropertiesPanel";
import { ReportView } from "../components/ReportView";
import { ScoreGauges } from "../components/ScoreGauges";
import { Alert, Button, Card, Field } from "../components/ui";

export function ReportDetailPage() {
  const { id = "" } = useParams();
  const [data, setData] = useState<{ current: Report; previous: Report | null } | null>(null);
  const [showDiff, setShowDiff] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    api.compare(id).then(setData).catch((e) => setError(e.message));
  }, [id]);

  if (error) return <Alert>{error}</Alert>;
  if (!data) return <p className="text-slate-400">Loading…</p>;
  const { current, previous } = data;

  const remove = async () => {
    if (!confirm("Delete this report?")) return;
    await api.deleteReport(current.id);
    navigate("/reports");
  };

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-6">
        <h1 className="text-xl font-semibold text-slate-900">{current.topic}</h1>

        {showDiff && previous && (
          <Card className="p-5">
            <DiffView oldText={previous.report} newText={current.report} />
          </Card>
        )}

        <Card className="p-5">
          <ReportView report={current.report} sources={current.sources} />
        </Card>
      </div>

      <PropertiesPanel>
        <Field label="Created">{new Date(current.created_at).toLocaleString()}</Field>
        <Field label="Sources">{current.sources.length} cited</Field>
        <Field label="Quality">
          <ScoreGauges scores={current.scores} />
        </Field>
        <Field label="Actions">
          <div className="flex flex-wrap gap-2">
            {previous ? (
              <Button type="button" onClick={() => setShowDiff((v) => !v)}>
                {showDiff ? "Hide changes" : "Compare with previous"}
              </Button>
            ) : (
              <span className="text-sm text-slate-400">No earlier report on this topic to compare with.</span>
            )}
            <Button type="button" variant="danger" onClick={remove}>
              Delete
            </Button>
          </div>
        </Field>
      </PropertiesPanel>
    </div>
  );
}
