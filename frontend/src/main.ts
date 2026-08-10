import "./style.css";
import { GATEWAY_URL, streamResearch, submitResearch } from "./api";
import { createTimeline, renderCitations, renderFinalAnswer } from "./timeline";
import type { EventData, ErrorData, ResultData, StreamEvent } from "./types";

const app = document.querySelector<HTMLDivElement>("#app")!;

app.innerHTML = `
  <div class="page">
    <header class="page__header">
      <h1>Agentic RAG — Research Trace</h1>
      <p class="muted">
        Ask a question and watch the Researcher → Critic → Synthesizer graph run live,
        streamed from the FastAPI SSE gateway at <code>${GATEWAY_URL}</code>.
      </p>
    </header>

    <form id="question-form" class="question-form">
      <textarea
        id="question-input"
        class="question-form__input"
        placeholder="e.g. How does hybrid retrieval combine BM25 and vector search?"
        rows="2"
        required
      ></textarea>
      <button id="submit-btn" type="submit" class="question-form__submit">Research</button>
    </form>

    <p id="status-line" class="status-line" hidden></p>

    <div class="layout">
      <section class="panel">
        <h2>Agent trace</h2>
        <ol id="timeline" class="timeline"></ol>
      </section>

      <section class="panel">
        <h2>Answer</h2>
        <div id="answer" class="answer">
          <p class="muted">No answer yet — submit a question above.</p>
        </div>

        <h2>Citations</h2>
        <div id="citations"></div>
      </section>
    </div>
  </div>
`;

const form = document.querySelector<HTMLFormElement>("#question-form")!;
const input = document.querySelector<HTMLTextAreaElement>("#question-input")!;
const submitBtn = document.querySelector<HTMLButtonElement>("#submit-btn")!;
const statusLine = document.querySelector<HTMLParagraphElement>("#status-line")!;
const timelineRoot = document.querySelector<HTMLOListElement>("#timeline")!;
const answerRoot = document.querySelector<HTMLDivElement>("#answer")!;
const citationsRoot = document.querySelector<HTMLDivElement>("#citations")!;

const timeline = createTimeline(timelineRoot);

let activeStream: ReturnType<typeof streamResearch> | null = null;

function setStatus(text: string, kind: "info" | "error" | "success" = "info"): void {
  statusLine.textContent = text;
  statusLine.hidden = false;
  statusLine.className = `status-line status-line--${kind}`;
}

function setBusy(busy: boolean): void {
  submitBtn.disabled = busy;
  input.disabled = busy;
  submitBtn.textContent = busy ? "Researching…" : "Research";
}

form.addEventListener("submit", async (evt) => {
  evt.preventDefault();
  const question = input.value.trim();
  if (!question) return;

  activeStream?.close();
  timeline.clear();
  answerRoot.innerHTML = '<p class="muted">Waiting for the agent trace…</p>';
  citationsRoot.innerHTML = "";
  setBusy(true);
  setStatus("Submitting question…");

  try {
    const { task_id } = await submitResearch(question);
    setStatus(`Task ${task_id} — streaming live trace…`);

    activeStream = streamResearch(
      task_id,
      (event: StreamEvent<EventData>) => {
        if (event.type === "result") {
          const result = event.data as ResultData;
          renderFinalAnswer(answerRoot, result);
          renderCitations(citationsRoot, result.sources);
          setStatus(
            result.error ? `Completed with a warning: ${result.error}` : "Research complete.",
            result.error ? "error" : "success"
          );
          setBusy(false);
          return;
        }
        if (event.type === "error") {
          const err = event.data as ErrorData;
          timeline.markError(err.message);
          setStatus(`Failed: ${err.message}`, "error");
          setBusy(false);
          return;
        }
        timeline.dispatch(event);
      },
      () => {
        // Connection-level error (network drop, server gone). Only surface
        // it if we never reached a terminal event.
        if (!submitBtn.disabled) return;
        setStatus("Connection to the gateway was interrupted.", "error");
        setBusy(false);
      }
    );
  } catch (err) {
    setStatus(`Could not submit question: ${(err as Error).message}`, "error");
    setBusy(false);
  }
});
