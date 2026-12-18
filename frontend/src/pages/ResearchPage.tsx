import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, downloadPdf } from "../api";
import { PropertiesPanel } from "../components/PropertiesPanel";
import { ReportView } from "../components/ReportView";
import { ScoreGauges } from "../components/ScoreGauges";
import { Alert, Button, Card, Field, Pill, inputClass } from "../components/ui";
import { useJob } from "../jobContext";

export function ResearchPage() {
  const [topic, setTopic] = useState("");
  const { jobId, result, scores, error, running, start, cost } = useJob();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (topic.trim()) start(topic.trim());
  };

  const done = result?.status === "done" ? result : null;
  const failed = result && (result.status === "error" || result.status === "blocked") ? result : null;

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-6">
        <Card className="p-5">
          <Pill tone="indigo">New research</Pill>
          <h1 className="mt-3 text-xl font-semibold text-slate-900">What should I research?</h1>
          <p className="mt-1 mb-4 text-sm text-slate-500">
            Five agents plan the questions, search the web, summarize the evidence, write a cited report and check it.
          </p>
          <form onSubmit={submit} className="flex flex-col gap-2 sm:flex-row">
            <input
              className={inputClass}
              placeholder="e.g. How do solid-state batteries work?"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              maxLength={500}
            />
            <Button variant="primary" className="sm:w-40" disabled={running || !topic.trim()}>
              {running ? "Researching…" : "Start research"}
            </Button>
          </form>
        </Card>

        {error && <Alert>{error}</Alert>}
        {failed && (
          <Alert>
            <span className="font-semibold">
              {failed.status === "blocked" ? "Blocked by the safety guardrail: " : "Error: "}
            </span>
            {failed.error}
          </Alert>
        )}

        {done && (
          <Card className="p-5">
            <ReportView report={done.report} sources={done.sources} />
          </Card>
        )}
      </div>

      <PropertiesPanel>
        <Field label="Status">
          <StatusPill running={running} status={result?.status} error={error} />
        </Field>

        {done && <Field label="Topic">{done.topic}</Field>}
        {done && <Field label="Sources">{done.sources.length} cited</Field>}

        {done && (
          <Field label="Quality">
            <ScoreGauges scores={scores} />
          </Field>
        )}

        {cost && (
          <Field label="Tokens">
            {cost.input_tokens.toLocaleString()} in · {cost.output_tokens.toLocaleString()} out
            <span className="ml-1 text-slate-400">(~${cost.usd.toFixed(3)})</span>
          </Field>
        )}

        <Field label="Actions">
          <div className="flex flex-wrap gap-2">
            {done && jobId && (
              <Button type="button" onClick={() => downloadPdf(jobId)}>
                Download PDF
              </Button>
            )}
            {done && (
              <Link
                className="inline-flex items-center rounded-lg border border-slate-200 bg-white px-3.5 py-2
                           text-sm font-medium text-slate-700 hover:bg-slate-50"
                to={`/reports/${done.report_id}`}
              >
                Compare
              </Link>
            )}
            {running && jobId && (
              <Button type="button" variant="danger" onClick={() => api.cancel(jobId)}>
                Cancel
              </Button>
            )}
            {!running && !done && <span className="text-sm text-slate-400">Start a job to see actions.</span>}
          </div>
        </Field>
      </PropertiesPanel>
    </div>
  );
}

function StatusPill({ running, status, error }: { running: boolean; status?: string; error: string | null }) {
  if (running) return <Pill tone="indigo">Running</Pill>;
  if (status === "done") return <Pill tone="emerald">Done</Pill>;
  // A guardrail refusal arrives as a 400, so it reads as an error. Say what it really was.
  if (status === "blocked" || error?.toLowerCase().includes("blocked")) return <Pill tone="amber">Blocked</Pill>;
  if (status === "error" || error) return <Pill tone="rose">Error</Pill>;
  return <Pill>Idle</Pill>;
}
