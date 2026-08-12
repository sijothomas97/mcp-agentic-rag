/**
 * Thin client for the FastAPI SSE gateway (src/mcp_rag/gateway.py).
 */
import type { EventData, EventType, ResearchResponse, StreamEvent } from "./types";

// Overridable at build time via VITE_GATEWAY_URL; defaults to same host on
// the gateway's default port so `npm run dev` works against a locally-run
// `uv run -m mcp_rag.gateway` or the docker-compose `gateway` service.
const GATEWAY_URL: string =
  (import.meta.env.VITE_GATEWAY_URL as string | undefined) ?? "http://localhost:8002";

export async function submitResearch(question: string): Promise<ResearchResponse> {
  const res = await fetch(`${GATEWAY_URL}/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`submit failed (${res.status}): ${detail}`);
  }
  return (await res.json()) as ResearchResponse;
}

const EVENT_TYPES: EventType[] = [
  "step_started",
  "step_finished",
  "sub_query",
  "critique",
  "sources",
  "result",
  "error",
];

export interface StreamHandle {
  close: () => void;
  /** Resolves once the stream reaches a terminal event (result/error) or closes. */
  done: Promise<void>;
}

/**
 * Subscribe to the typed SSE trace for `taskId`. Calls `onEvent` for every
 * frame in arrival order and resolves `done` after a terminal event or
 * connection close.
 */
export function streamResearch(
  taskId: string,
  onEvent: (event: StreamEvent<EventData>) => void,
  onError?: (err: Event) => void
): StreamHandle {
  const source = new EventSource(`${GATEWAY_URL}/research/${taskId}/events`);
  let resolveDone: () => void;
  const done = new Promise<void>((resolve) => {
    resolveDone = resolve;
  });

  const finish = () => {
    source.close();
    resolveDone();
  };

  for (const type of EVENT_TYPES) {
    source.addEventListener(type, (evt) => {
      const messageEvent = evt as MessageEvent<string>;
      let data: EventData;
      try {
        data = JSON.parse(messageEvent.data) as EventData;
      } catch {
        return;
      }
      const seq = Number(messageEvent.lastEventId) || 0;
      onEvent({ type, task_id: taskId, seq, data });
      if (type === "result" || type === "error") {
        finish();
      }
    });
  }

  source.onerror = (evt) => {
    onError?.(evt);
    // readyState CLOSED means the browser gave up (e.g. server gone); treat
    // as terminal so the UI doesn't spin forever.
    if (source.readyState === EventSource.CLOSED) {
      finish();
    }
  };

  return {
    close: finish,
    done,
  };
}

export { GATEWAY_URL };
