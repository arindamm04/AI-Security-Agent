import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamProgress, type JobResult, type ProgressEvent, type Scores } from "../api";

// Runs one research job: start it, stream progress, then fetch the result and (later) the scores.
export function useResearchJob() {
  const [jobId, setJobId] = useState<string | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [result, setResult] = useState<JobResult | null>(null);
  const [scores, setScores] = useState<Scores | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const sessionRef = useRef<string>(localStorage.getItem("sessionId") ?? "");

  const start = useCallback(async (topic: string) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setEvents([]); setResult(null); setScores(null); setError(null); setRunning(true);
    try {
      const { job_id, session_id } = await api.startResearch(topic, sessionRef.current);
      sessionRef.current = session_id;
      localStorage.setItem("sessionId", session_id);
      setJobId(job_id);
      await streamProgress(job_id, (e) => setEvents((prev) => [...prev, e]), controller.signal);
      setResult(await api.result(job_id));
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  }, []);

  // Scores are computed in the background after the report; poll a few times until they appear.
  useEffect(() => {
    if (!jobId || result?.status !== "done") return;
    let tries = 0;
    const timer = setInterval(async () => {
      const s = await api.scores(jobId).catch(() => null);
      if (s?.scores || ++tries > 20) {
        if (s?.scores) setScores(s.scores);
        clearInterval(timer);
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [jobId, result]);

  useEffect(() => () => abortRef.current?.abort(), []);

  return { jobId, events, result, scores, error, running, start };
}
