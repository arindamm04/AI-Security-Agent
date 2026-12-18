import { Route, Routes } from "react-router-dom";
import { RequireAuth, useAuth } from "./auth";
import { SideBar } from "./components/SideBar";
import { TopBar } from "./components/TopBar";
import { LoginPage } from "./pages/LoginPage";
import { ReportDetailPage } from "./pages/ReportDetailPage";
import { ReportsPage } from "./pages/ReportsPage";
import { ResearchPage } from "./pages/ResearchPage";

// Three panes, like a builder tool: top bar, left sidebar (nav + live pipeline),
// and a canvas whose pages bring their own properties panel on the right.
export function App() {
  const { user } = useAuth();

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800">
      <TopBar />
      <div className="mx-auto flex max-w-[1400px] flex-col gap-6 p-6 lg:flex-row">
        {user && <SideBar />}
        <main className="min-w-0 flex-1">
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<RequireAuth><ResearchPage /></RequireAuth>} />
            <Route path="/reports" element={<RequireAuth><ReportsPage /></RequireAuth>} />
            <Route path="/reports/:id" element={<RequireAuth><ReportDetailPage /></RequireAuth>} />
          </Routes>
        </main>
      </div>
    </div>
  );
}
