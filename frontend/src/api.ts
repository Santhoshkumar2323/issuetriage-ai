export type Duplicate = {
  checked: boolean;
  is_duplicate: boolean;
  of_issue: number | null;
  score: number | null;
  reason: string | null;
};

export type TriageDetail = {
  type: "bug" | "feature" | "question";
  priority: "P0" | "P1" | "P2" | "P3";
  missing_info: string[];
  files_mentioned: string[];
  summary: string;
  confidence: number;
  duplicate: Duplicate;
};

export type Triage = {
  repo: string;
  issue_number: number;
  title: string;
  result: TriageDetail;
  provider: string;
  latency_ms: number;
  labels: string[];
  comment: string | null;
  posted: boolean;
  note: string | null;
};

export type Stats = {
  issues_triaged: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  duplicates_found: number;
  by_provider: Record<string, number>;
  failed_jobs_waiting: number;
};

type JobState =
  | { status: "queued" | "running" | "expired" }
  | { status: "done"; result: Triage }
  | { status: "error"; message: string };

type ErrorBody = { detail?: unknown; job_id?: string };

function errorText(body: ErrorBody, fallback: string): string {
  const detail = body.detail;
  const first = Array.isArray(detail) ? (detail[0] as { msg?: string } | undefined)?.msg : detail;
  return String(first ?? fallback).replace(/^Value error, /, "");
}

async function startTriage(url: string): Promise<string> {
  const response = await fetch("/triage-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  const body: ErrorBody = await response.json().catch(() => ({}));
  if (!response.ok || !body.job_id) throw new Error(errorText(body, "Could not start the triage"));
  return body.job_id;
}

async function checkJob(jobId: string): Promise<JobState> {
  const response = await fetch(`/triage-url/${jobId}`);
  return response.json();
}

export async function triage(url: string, onStatus: (text: string) => void): Promise<Triage> {
  const jobId = await startTriage(url);
  for (let attempt = 0; attempt < 80; attempt++) {
    const state = await checkJob(jobId);
    if (state.status === "done") return state.result;
    if (state.status === "error") throw new Error(state.message);
    if (state.status === "expired") throw new Error("The job expired, please try again");
    onStatus(state.status === "running" ? "Triaging..." : "Waiting in the queue...");
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
  throw new Error("Timed out waiting for the result");
}

export async function getStats(): Promise<Stats> {
  const response = await fetch("/stats");
  if (!response.ok) throw new Error("Stats unavailable");
  return response.json();
}