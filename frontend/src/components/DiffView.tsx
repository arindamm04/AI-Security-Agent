import { diffLines } from "diff";

// Side-by-side comparison: removed lines red on the left, added lines green on the right.
export function DiffView({ oldText, newText }: { oldText: string; newText: string }) {
  const parts = diffLines(oldText, newText);
  return (
    <div className="grid gap-3 font-mono text-xs md:grid-cols-2">
      <Column title="Previous" parts={parts} side="old" />
      <Column title="Latest" parts={parts} side="new" />
    </div>
  );
}

function Column({ title, parts, side }: { title: string; parts: ReturnType<typeof diffLines>; side: "old" | "new" }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="mb-2 font-sans text-sm font-semibold text-slate-700">{title}</div>
      {parts.map((p, i) => {
        if ((side === "old" && p.added) || (side === "new" && p.removed)) return null;
        const cls = p.added
          ? "bg-emerald-100 text-emerald-800"
          : p.removed
            ? "bg-rose-100 text-rose-800"
            : "text-slate-500";
        return (
          <pre key={i} className={`rounded px-1 whitespace-pre-wrap ${cls}`}>
            {p.value}
          </pre>
        );
      })}
    </div>
  );
}
