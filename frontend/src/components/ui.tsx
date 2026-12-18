import type { ButtonHTMLAttributes, ReactNode } from "react";

// The shared look of the app lives here, so a colour or radius is changed in one place.

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>{children}</div>;
}

const VARIANTS = {
  primary: "border-transparent bg-indigo-600 text-white hover:bg-indigo-700",
  ghost: "border-slate-200 bg-white text-slate-700 hover:bg-slate-50",
  danger: "border-rose-200 bg-white text-rose-600 hover:bg-rose-50",
} as const;

export function Button({
  variant = "ghost",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof VARIANTS }) {
  return (
    <button
      {...rest}
      className={`inline-flex items-center justify-center rounded-lg border px-3.5 py-2 text-sm font-medium
                  transition disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${className}`}
    />
  );
}

const TONES = {
  slate: "bg-slate-100 text-slate-600 ring-slate-200",
  indigo: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  emerald: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  amber: "bg-amber-50 text-amber-700 ring-amber-200",
  rose: "bg-rose-50 text-rose-700 ring-rose-200",
} as const;

export function Pill({ tone = "slate", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold
                  ring-1 ring-inset ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

// Small caps heading above a group, like "WORKSPACE" in the sidebar.
export function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="px-1 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{children}</div>;
}

// One labelled row of the properties panel.
export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="border-t border-slate-100 py-2.5 first:border-t-0 first:pt-0">
      <div className="mb-1 text-xs font-medium text-slate-500">{label}</div>
      <div className="text-sm break-words text-slate-800">{children}</div>
    </div>
  );
}

export function Alert({ tone = "rose", children }: { tone?: "rose" | "amber"; children: ReactNode }) {
  const cls = tone === "rose" ? "border-rose-200 bg-rose-50 text-rose-700" : "border-amber-200 bg-amber-50 text-amber-800";
  return <div className={`rounded-xl border px-4 py-3 text-sm ${cls}`}>{children}</div>;
}

export const inputClass =
  "w-full rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-800 " +
  "placeholder:text-slate-400 focus:border-indigo-400 focus:ring-2 focus:ring-indigo-100 focus:outline-none";
