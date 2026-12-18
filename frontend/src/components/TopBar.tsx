import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { Button, Pill } from "./ui";

export function TopBar() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const deleteAccount = async () => {
    if (!confirm("Delete your account and all your reports? This cannot be undone.")) return;
    await api.deleteAccount();
    logout();
  };

  return (
    <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] items-center gap-3 px-6 py-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-600 font-bold text-white">
          R
        </div>
        <div className="min-w-0">
          <div className="truncate font-semibold text-slate-900">Research Agent</div>
          <div className="truncate text-xs text-slate-500">Secure AI research assistant</div>
        </div>

        {user && (
          <div className="ml-auto flex items-center gap-2">
            <span className="hidden max-w-[16rem] truncate text-sm text-slate-500 md:inline">{user.email}</span>
            {user.role === "admin" && <Pill tone="indigo">admin</Pill>}
            <Button type="button" variant="danger" className="hidden lg:inline-flex" onClick={deleteAccount}>
              Delete account
            </Button>
            <Button type="button" onClick={logout}>
              Log out
            </Button>
            <Button type="button" variant="primary" onClick={() => navigate("/")}>
              New research
            </Button>
          </div>
        )}
      </div>
    </header>
  );
}
