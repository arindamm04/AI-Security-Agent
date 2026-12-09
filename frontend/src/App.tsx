import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { RequireAuth, useAuth } from "./auth";
import { ResearchPage } from "./pages/ResearchPage";
import { ReportsPage } from "./pages/ReportsPage";
import { ReportDetailPage } from "./pages/ReportDetailPage";
import { LoginPage } from "./pages/LoginPage";

export function App() {
  const { user, logout } = useAuth();
  const link = ({ isActive }: { isActive: boolean }) =>
    `px-3 py-1 rounded ${isActive ? "bg-slate-800 text-white" : "text-slate-400 hover:text-white"}`;

  const deleteAccount = async () => {
    if (!confirm("Delete your account and all your reports? This cannot be undone.")) return;
    await api.deleteAccount();
    logout();
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="text-xl font-semibold text-sky-300">Research Agent</div>
        {user && (
          <>
            <nav className="flex gap-1">
              <NavLink to="/" end className={link}>New research</NavLink>
              <NavLink to="/reports" className={link}>My reports</NavLink>
            </nav>
            <div className="flex items-center gap-3 text-sm text-slate-400">
              <span>{user.email}{user.role === "admin" && " (admin)"}</span>
              <button className="hover:text-white" onClick={logout}>Log out</button>
              <button className="hover:text-rose-400" onClick={deleteAccount}>Delete account</button>
            </div>
          </>
        )}
      </header>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<RequireAuth><ResearchPage /></RequireAuth>} />
        <Route path="/reports" element={<RequireAuth><ReportsPage /></RequireAuth>} />
        <Route path="/reports/:id" element={<RequireAuth><ReportDetailPage /></RequireAuth>} />
      </Routes>
    </div>
  );
}
