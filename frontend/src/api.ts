// One place for every call to the FastAPI backend.
// Dev: "/api" goes through the Vite proxy. Production: set VITE_API_URL to the backend's URL.
export const API_BASE = import.meta.env.VITE_API_URL ?? "/api";

export type Source = { id: number; url: string; title: string };
export type Scores = Partial<Record<"relevance" | "completeness" | "hallucination_risk" | "overall_quality", number>>;
export type JobResult =
  | { status: "pending" }
  | { status: "done"; report_id: string; topic: string; report: string; sources: Source[] }
  | { status: "error" | "blocked"; error: string };
export type ReportSummary = { id: string; topic: string; preview: string; created_at: string; scores: Scores | null };
export type Report = ReportSummary & { report: string; sources: Source[] };
export type ProgressEvent = { stage: string; status: "start" | "done"; detail: string; ts: number };

export type User = { id: string; email: string; role: "user" | "admin" };

// Phase 4: the JWT from login is sent as "Authorization: Bearer <token>".
// (localStorage is simple; an httpOnly cookie is safer against XSS - a good next step.)
export const tokenStore = {
  get: () => localStorage.getItem("token"),
  set: (t: string) => localStorage.setItem("token", t),
  clear: () => localStorage.removeItem("token"),
};

export function authHeaders(): Record<string, string> {
  const token = tokenStore.get();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...(init.headers ?? {}) },
  });
  if (res.status === 401 && tokenStore.get()) {
    tokenStore.clear(); // expired or invalid token: send the user back to login
    window.location.assign("/login");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

type AuthResponse = { access_token: string; user: User };

export const api = {
  signup: (email: string, password: string) =>
    request<AuthResponse>("/auth/signup", { method: "POST", body: JSON.stringify({ email, password }) }),
  login: (email: string, password: string) =>
    request<AuthResponse>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  me: () => request<User>("/auth/me"),
  deleteAccount: () => request<{ deleted: boolean }>("/auth/me", { method: "DELETE" }),
  cancel: (jobId: string) => request<{ cancelling: boolean }>(`/jobs/${jobId}/cancel`, { method: "POST" }),
  cost: (jobId: string) =>
    request<{ input_tokens: number; output_tokens: number; usd: number }>(`/result/${jobId}/cost`),
  deleteReport: (id: string) => request<{ deleted: boolean }>(`/reports/${id}`, { method: "DELETE" }),
  startResearch: (topic: string, sessionId: string) =>
    request<{ job_id: string; session_id: string }>("/research", {
      method: "POST",
      body: JSON.stringify({ topic, session_id: sessionId, output_format: "text" }),
    }),
  result: (jobId: string) => request<JobResult>(`/result/${jobId}`),
  scores: (jobId: string) => request<{ status: string; scores?: Scores }>(`/result/${jobId}/scores`),
  reports: (q = "") => request<{ reports: ReportSummary[] }>(`/reports?q=${encodeURIComponent(q)}`),
  report: (id: string) => request<Report>(`/reports/${id}`),
  compare: (id: string) => request<{ current: Report; previous: Report | null }>(`/reports/${id}/compare`),
};

// The PDF link must send auth headers, which a plain <a href> cannot do.
// So: fetch the bytes with headers, wrap them in a Blob, and click a temporary link.
export async function downloadPdf(jobId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/result/${jobId}/pdf`, { headers: authHeaders() });
  if (!res.ok) throw new Error("PDF not available");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `report-${jobId}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}

// Server-Sent Events over fetch (EventSource cannot send auth headers).
// Reads the response body as a stream and calls onEvent for every `data: {...}` message.
export async function streamProgress(jobId: string, onEvent: (e: ProgressEvent) => void, signal: AbortSignal) {
  const res = await fetch(`${API_BASE}/stream/${jobId}`, { headers: authHeaders(), signal });
  if (!res.ok || !res.body) throw new Error("Progress stream unavailable");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const messages = buffer.split("\n\n");
    buffer = messages.pop() ?? ""; // keep the unfinished tail for the next chunk
    for (const msg of messages) {
      const line = msg.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)) as ProgressEvent);
    }
  }
}
