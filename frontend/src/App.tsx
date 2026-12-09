import { useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { ResearchPage } from "./pages/ResearchPage";
import { ReportsPage } from "./pages/ReportsPage";
import { ReportDetailPage } from "./pages/ReportDetailPage";

export function App() {
  const [apiKey, setApiKey] = useState(localStorage.getItem("apiKey") ?? "");
  const link = ({ isActive }: { isActive: boolean }) =>
    `px-3 py-1 rounded ${isActive ? "bg-slate-800 text-white" : "text-slate-400 hover:text-white"}`;

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="text-xl font-semibold text-sky-300">Research Agent</div>
        <nav className="flex gap-1">
          <NavLink to="/" end className={link}>New research</NavLink>
          <NavLink to="/reports" className={link}>My reports</NavLink>
        </nav>
        <input
          type="password"
          className="w-44 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm"
          placeholder="API key (if set)"
          value={apiKey}
          onChange={(e) => { setApiKey(e.target.value); localStorage.setItem("apiKey", e.target.value); }}
        />
      </header>
      <Routes>
        <Route path="/" element={<ResearchPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/reports/:id" element={<ReportDetailPage />} />
      </Routes>
    </div>
  );
}
