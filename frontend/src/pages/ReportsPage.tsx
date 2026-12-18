import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type ReportSummary } from "../api";
import { PropertiesPanel } from "../components/PropertiesPanel";
import { Alert, Card, Field, inputClass } from "../components/ui";

// "My reports": every saved report, newest first, with a search box.
export function ReportsPage() {
  const [q, setQ] = useState("");
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Wait 300 ms after the last keystroke before searching (debounce)
    const t = setTimeout(() => {
      api.reports(q).then((r) => setReports(r.reports)).catch((e) => setError(e.message));
    }, 300);
    return () => clearTimeout(t);
  }, [q]);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-4">
        <div>
          <h1 className="mb-1 text-xl font-semibold text-slate-900">My reports</h1>
          <p className="text-sm text-slate-500">Only you can open these. Another account gets “not found”.</p>
        </div>

        <input
          className={inputClass}
          placeholder="Search reports…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />

        {error && <Alert>{error}</Alert>}

        <ul className="space-y-2.5">
          {reports.map((r) => (
            <li key={r.id}>
              <Link to={`/reports/${r.id}`} className="block">
                <Card className="p-4 transition hover:border-indigo-300 hover:shadow-md">
                  <div className="flex justify-between gap-4">
                    <span className="font-medium text-slate-900">{r.topic}</span>
                    <span className="shrink-0 text-xs text-slate-400">
                      {new Date(r.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-sm text-slate-500">{r.preview}</p>
                </Card>
              </Link>
            </li>
          ))}
          {reports.length === 0 && !error && (
            <li>
              <Card className="p-6 text-center text-sm text-slate-400">
                {q ? "No report matches that search." : "No reports yet. Start one from New research."}
              </Card>
            </li>
          )}
        </ul>
      </div>

      <PropertiesPanel title="Library">
        <Field label="Saved reports">{reports.length}</Field>
        <Field label="Search">{q ? `Filtering by “${q}”` : "Showing everything"}</Field>
        <Field label="Privacy">Each report is tied to your user id in Postgres.</Field>
      </PropertiesPanel>
    </div>
  );
}
