import type {
  ResearchCreatePayload,
  ResearchCreateResponse,
  ResearchJobResponse,
} from "@/types/veritas";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export async function createResearchJob(
  payload: ResearchCreatePayload
): Promise<ResearchCreateResponse> {
  const res = await fetch(`${API_BASE}/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`Failed to create research job (${res.status})`);
  }
  return res.json();
}

export async function getResearchJob(
  jobId: string
): Promise<ResearchJobResponse> {
  const res = await fetch(`${API_BASE}/research/${jobId}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch job ${jobId} (${res.status})`);
  }
  return res.json();
}

export async function resumeResearchJob(
  jobId: string,
  approved = true
): Promise<{ job_id: string; status: string }> {
  const res = await fetch(`${API_BASE}/research/${jobId}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  if (!res.ok) {
    throw new Error(`Failed to resume job ${jobId} (${res.status})`);
  }
  return res.json();
}

export function getStreamUrl(jobId: string): string {
  return `${API_BASE}/research/${jobId}/stream`;
}

export function getExportUrl(
  jobId: string,
  format: "bibtex" | "markdown"
): string {
  return `${API_BASE}/research/${jobId}/export/${format}`;
}

export async function getHealthStatus(): Promise<{ status: string }> {
  const res = await fetch(`${API_BASE}/health`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Health check failed (${res.status})`);
  }
  return res.json();
}
