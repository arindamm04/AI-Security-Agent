import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Source } from "../api";

// Renders the report as Markdown. Citation markers like [2] become links to the sources panel.
// React escapes all text it renders, so report content can never inject HTML or scripts.
export function ReportView({ report, sources }: { report: string; sources: Source[] }) {
  const body = report.split(/\n## Sources\n/)[0]; // the panel below shows sources instead
  const linked = body.replace(/\[(\d+)\]/g, (_m, n) => `[[${n}]](#source-${n})`);

  return (
    <div className="space-y-6">
      <article className="report">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            a: ({ href, children }) =>
              href?.startsWith("#source-") ? (
                <a className="cite" href={href}>{children}</a>
              ) : (
                <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
              ),
          }}
        >
          {linked}
        </ReactMarkdown>
      </article>
      {sources.length > 0 && <SourcesPanel sources={sources} />}
    </div>
  );
}

export function SourcesPanel({ sources }: { sources: Source[] }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <h2 className="mb-2 text-sm font-semibold text-slate-900">Sources</h2>
      <ol className="space-y-1.5 text-sm">
        {sources.map((s) => (
          <li key={s.id} id={`source-${s.id}`} className="scroll-mt-24 rounded px-1 target:bg-indigo-100">
            <span className="mr-2 font-medium text-slate-400">[{s.id}]</span>
            <a className="text-indigo-600 hover:underline" href={s.url} target="_blank" rel="noreferrer noopener">
              {s.title}
            </a>
          </li>
        ))}
      </ol>
    </section>
  );
}
