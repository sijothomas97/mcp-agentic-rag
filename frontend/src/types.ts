/**
 * Types mirroring the FastAPI gateway's typed SSE event stream.
 *
 * Kept in sync by hand with:
 *   - src/mcp_rag/events.py  (StreamEvent, EventType, per-event `data` shapes)
 *   - src/mcp_rag/gateway.py (POST /research, GET /research/{id}/events)
 */

export type EventType =
  | "step_started"
  | "step_finished"
  | "sub_query"
  | "critique"
  | "sources"
  | "result"
  | "error";

export type NodeName = "researcher" | "critic" | "synthesizer";

export interface Source {
  title?: string;
  content?: string;
  score?: number;
  url?: string;
  source?: string;
  [key: string]: unknown;
}

export interface StepStartedData {
  step: NodeName;
}

export interface StepFinishedData {
  step: NodeName;
  output: Record<string, unknown>;
}

export interface SubQueryData {
  query: string;
  index: number;
}

export interface CritiqueData {
  critique: string;
  needs_more: boolean;
  loop: number;
}

export interface SourcesData {
  sources: Source[];
  low_confidence: boolean;
  error?: string | null;
}

export interface ResultData {
  answer: string;
  sources: Source[];
  critique: string;
  critiques: string[];
  steps: string[];
  loops: number;
  sub_queries: string[];
  error?: string | null;
}

export interface ErrorData {
  message: string;
}

export type EventData =
  | StepStartedData
  | StepFinishedData
  | SubQueryData
  | CritiqueData
  | SourcesData
  | ResultData
  | ErrorData;

export interface StreamEvent<T extends EventData = EventData> {
  type: EventType;
  task_id: string;
  seq: number;
  data: T;
}

export interface ResearchResponse {
  task_id: string;
  status: string;
}
