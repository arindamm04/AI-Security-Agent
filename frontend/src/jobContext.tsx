import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "./api";
import { useResearchJob } from "./hooks/useResearchJob";

type Cost = { input_tokens: number; output_tokens: number; usd: number };
type JobState = ReturnType<typeof useResearchJob> & { cost: Cost | null };

const JobContext = createContext<JobState | null>(null);

// One research job, shared by the sidebar pipeline, the canvas and the properties panel.
// It lives above the routes, so a running job survives a visit to "My reports".
export function JobProvider({ children }: { children: ReactNode }) {
  const job = useResearchJob();
  const [cost, setCost] = useState<Cost | null>(null);
  const { jobId, result } = job;

  // Phase 6: once the report is finished, show what it cost.
  useEffect(() => {
    setCost(null);
    if (result?.status === "done" && jobId) api.cost(jobId).then(setCost).catch(() => {});
  }, [result, jobId]);

  return <JobContext.Provider value={{ ...job, cost }}>{children}</JobContext.Provider>;
}

export function useJob() {
  const ctx = useContext(JobContext);
  if (!ctx) throw new Error("useJob must be used inside JobProvider");
  return ctx;
}
