export type Mode = "live" | "replay" | "test";

export type Count = {
  kind: "person_count";
  count: number;
  camera_session_id: string;
  inference_ms: number;
  model_id: string;
};

export type InterfaceSample = {
  kind: "interface_sample";
  interface: string;
  interval_s: number;
  bytes_received: number;
  bytes_sent: number;
};

export type Prediction = {
  kind: "intrusion_prediction";
  flow_id: string;
  model_id: string;
  score: number;
  threshold: number;
  is_intrusion: boolean;
  review_only?: "single_packet" | "zero_duration" | null;
  inference_ms: number;
  experimental: boolean;
};

type Alert = {
  kind: "alert";
  evidence: string[];
  category: "network" | "correlated" | "service_review" | "app_review";
  severity: "warning" | "high";
  score: number | null;
  explanation: string;
};

type Status = {
  kind: "sensor_status";
  component: string;
  state: string;
  reason: string;
};

type Payload = Count | InterfaceSample | Prediction | Alert | Status
  | { kind: "service_observation"; remote_port: number }
  | { kind: "watched_app" }
  | { kind: "flow_observation"; protocol: "TCP" | "UDP" | null;
      features: { duration_us: number; packets_forward: number; packets_backward: number; destination_port: number } };

export type TimelineItem = {
  cursor: string;
  event: { event_id: string; source_id: string; observed_at: string; mode: Mode; replay_run_id: string | null; payload: Payload };
};

export type Snapshot = { events: TimelineItem[]; cursor: string; oldest_cursor: string };
export type ArchiveReplay = { run_id: string; queued: number; model_id: string };
export type RuntimeState = {
  network: string;
  flows: string;
  flow_reason: string | null;
  browser: {
    page?: {transfer_bytes: number; measured: number; resources: number} | null;
    status: "active" | "dashboard" | "idle" | "awaiting" | "disabled" | "stale"; hostname: string | null; observed_at: string | null;
  };
  windows: string;
  windows_interface: string;
  windows_controls: boolean;
  windows_flow_choice: boolean;
  vision: string;
  vision_device: string | null;
  vision_model: string | null;
  camera_session_id: string | null;
  network_model: string | null;
  correlation: string;
  storage: string;
  journal: string;
  internet: string;
  freshness_s: number;
  cpu_percent: number;
  memory: { used_bytes: number; total_bytes: number };
  gpu: { allocated_bytes: number; reserved_bytes: number } | null;
  queue: { pending: number; capacity: number; dropped: number };
};

export type EvaluationCounts = { tn: number; fp: number; fn: number; tp: number };
export type Models = {
  archive_counts?: Record<string, EvaluationCounts>;
  selected: string | null;
  allow_experimental: boolean;
  network: Array<{ model_id: string; release: string; threshold: number }>;
  vision: string | null;
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, { ...options, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, body.message ?? "The local service could not complete the request.");
  }
  return response.json() as Promise<T>;
}

export function json(method: string, value: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) };
}

export function describe(error: unknown): string {
  return error instanceof Error ? error.message : "The local service is unavailable.";
}
