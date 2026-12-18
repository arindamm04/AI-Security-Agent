import type { ReactNode } from "react";
import { Card } from "./ui";

// The right-hand pane: whatever the current page knows about the thing on the canvas.
export function PropertiesPanel({ title = "Properties", children }: { title?: string; children: ReactNode }) {
  return (
    <Card className="h-fit p-4 xl:sticky xl:top-20">
      <h2 className="mb-3 text-sm font-semibold text-slate-900">{title}</h2>
      {children}
    </Card>
  );
}
