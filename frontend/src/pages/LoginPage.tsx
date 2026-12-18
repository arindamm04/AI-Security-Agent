import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../auth";
import { Alert, Button, Card, inputClass } from "../components/ui";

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
    setBusy(true);
    setError(null);
    try {
      await login(email, password, isSignup);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto mt-10 max-w-sm">
      <Card className="p-6">
        <h1 className="text-xl font-semibold text-slate-900">{isSignup ? "Create an account" : "Welcome back"}</h1>
        <p className="mt-1 mb-5 text-sm text-slate-500">
          {isSignup ? "Your reports are private to your account." : "Log in to run research and see your reports."}
        </p>

        <form onSubmit={submit} className="space-y-3">
          <input
            className={inputClass}
            type="email"
            placeholder="Email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <input
            className={inputClass}
            type="password"
            placeholder="Password (8+ characters)"
            minLength={8}
            autoComplete={isSignup ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          {error && <Alert>{error}</Alert>}
          <Button variant="primary" className="w-full" disabled={busy}>
            {busy ? "Please wait…" : isSignup ? "Sign up" : "Log in"}
          </Button>
        </form>

        <button
          type="button"
          className="mt-4 w-full text-sm text-slate-500 hover:text-indigo-600"
          onClick={() => {
            setIsSignup((v) => !v);
            setError(null);
          }}
        >
          {isSignup ? "Have an account? Log in" : "New here? Create an account"}
        </button>
      </Card>

      <p className="mt-4 text-center text-xs text-slate-400">
        Passwords are stored as bcrypt hashes, never as text.
      </p>
    </div>
  );
}
