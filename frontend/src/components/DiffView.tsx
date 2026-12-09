import { diffLines } from "diff";

// Side-by-side comparison: removed lines red on the left, added lines green on the right.
export function DiffView({ oldText, newText }: { oldText: string; newText: string }) {
  const parts = diffLines(oldText, newText);
  return (
    <div className="grid grid-cols-2 gap-2 font-mono text-xs">
      <Column title="Previous" parts={parts} side="old" />
      <Column title="Latest" parts={parts} side="new" />
    </div>
  );
}

function Column({ title, parts, side }: { title: string; parts: ReturnType<typeof diffLines>; side: "old" | "new" }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900 p-3">
      <div className="mb-2 font-sans text-sm font-semibold text-slate-300">{title}</div>
      {parts.map((p, i) => {
        if ((side === "old" && p.added) || (side === "new" && p.removed)) return null;
        const cls = p.added ? "bg-emerald-950 text-emerald-300" : p.removed ? "bg-rose-950 text-rose-300" : "text-slate-400";
        return <pre key={i} className={`whitespace-pre-wrap ${cls}`}>{p.value}</pre>;
      })}
    </div>
  );
}
