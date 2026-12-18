import { NavLink } from "react-router-dom";
import { useJob } from "../jobContext";
import { ProgressTimeline } from "./ProgressTimeline";
import { SectionLabel } from "./ui";

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `block rounded-lg px-3 py-2 text-sm font-medium transition ${
    isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
  }`;

export function SideBar() {
  const { events } = useJob();

  return (
    <aside className="w-full shrink-0 lg:w-56">
      <SectionLabel>Workspace</SectionLabel>
      <nav className="mb-6 space-y-1">
        <NavLink to="/" end className={linkClass}>
          New research
        </NavLink>
        <NavLink to="/reports" className={linkClass}>
          My reports
        </NavLink>
      </nav>

      <SectionLabel>Pipeline</SectionLabel>
      <ProgressTimeline events={events} />
    </aside>
  );
}
