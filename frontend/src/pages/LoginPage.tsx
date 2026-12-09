import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../auth";

export function LoginPage() {
  const { user, login } = useAuth();
  const [isSignup, setIsSignup] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try { await login(email, password, isSignup); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };

  const input = "w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2 outline-none focus:border-sky-500";
  return (
    <form onSubmit={submit} className="mx-auto mt-16 max-w-sm space-y-4">
      <h1 className="text-2xl font-semibold">{isSignup ? "Create an account" : "Log in"}</h1>
      <input className={input} type="email" placeholder="Email" autoComplete="email"
             value={email} onChange={(e) => setEmail(e.target.value)} required />
      <input className={input} type="password" placeholder="Password (8+ characters)" minLength={8}
             autoComplete={isSignup ? "new-password" : "current-password"}
             value={password} onChange={(e) => setPassword(e.target.value)} required />
      {error && <p className="text-sm text-rose-400">{error}</p>}
      <button disabled={busy} className="w-full rounded-lg bg-sky-600 py-2 font-medium text-white hover:bg-sky-500 disabled:opacity-50">
        {busy ? "Please wait…" : isSignup ? "Sign up" : "Log in"}
      </button>
      <button type="button" className="w-full text-sm text-slate-400 hover:text-white"
              onClick={() => { setIsSignup((v) => !v); setError(null); }}>
        {isSignup ? "Have an account? Log in" : "New here? Create an account"}
      </button>
    </form>
  );
}
