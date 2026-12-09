import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type ReportSummary } from "../api";

// "My Reports": every saved report, newest first, with a search box.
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
    <div className="space-y-4">
      <input
        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2 outline-none focus:border-sky-500"
        placeholder="Search reports…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {error && <p className="text-rose-400">{error}</p>}
      <ul className="space-y-2">
        {reports.map((r) => (
          <li key={r.id}>
            <Link to={`/reports/${r.id}`} className="block rounded-lg border border-slate-800 bg-slate-900 p-4 hover:border-sky-700">
              <div className="flex justify-between gap-4">
                <span className="font-medium">{r.topic}</span>
                <span className="shrink-0 text-xs text-slate-500">{new Date(r.created_at).toLocaleString()}</span>
              </div>
              <p className="mt-1 line-clamp-2 text-sm text-slate-400">{r.preview}</p>
            </Link>
          </li>
        ))}
        {reports.length === 0 && !error && <li className="text-slate-500">No reports yet.</li>}
      </ul>
    </div>
  );
}
