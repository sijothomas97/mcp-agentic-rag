/**
 * Renders the live agent trace (researcher → critic → synthesizer) as a
 * timeline of DOM nodes, plus citation cards for the final result.
 */
import type {
  CritiqueData,
  EventData,
  NodeName,
  ResultData,
  Source,
  StepFinishedData,
  StepStartedData,
  StreamEvent,
  SubQueryData,
  SourcesData,
} from "./types";

const NODE_LABEL: Record<NodeName, string> = {
  researcher: "Researcher",
  critic: "Critic",
  synthesizer: "Synthesizer",
};

const NODE_ICON: Record<NodeName, string> = {
  researcher: "\u{1F50D}", // magnifying glass
  critic: "\u{2696}\u{FE0F}", // balance scale
  synthesizer: "\u{1F9E9}", // puzzle piece
};

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function escapeHtml(s: string): string {
  const div = document.createElement("div");
  div.textContent = s;
  return div.innerHTML;
}

function sourceTitle(source: Source, index: number): string {
  return (
    (source.title as string | undefined) ||
    (source.source as string | undefined) ||
    (source.url as string | undefined) ||
    `Source ${index + 1}`
  );
}

function renderCitationCard(source: Source, index: number): HTMLElement {
  const card = el("li", "citation-card");
  const header = el("div", "citation-card__header");
  header.appendChild(el("span", "citation-card__index", `[${index + 1}]`));
  const titleText = sourceTitle(source, index);
  if (source.url) {
    const link = el("a", "citation-card__title", titleText);
    link.href = source.url as string;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    header.appendChild(link);
  } else {
    header.appendChild(el("span", "citation-card__title", titleText));
  }
  if (typeof source.score === "number") {
    header.appendChild(el("span", "citation-card__score", source.score.toFixed(3)));
  }
  card.appendChild(header);

  const content = (source.content as string | undefined) ?? "";
  if (content) {
    const snippet = content.length > 320 ? `${content.slice(0, 320)}…` : content;
    card.appendChild(el("p", "citation-card__snippet", snippet));
  }
  return card;
}

export function renderCitations(container: HTMLElement, sources: Source[]): void {
  container.innerHTML = "";
  if (sources.length === 0) {
    container.appendChild(el("p", "muted", "No sources retrieved."));
    return;
  }
  const list = el("ul", "citation-list");
  sources.forEach((source, i) => list.appendChild(renderCitationCard(source, i)));
  container.appendChild(list);
}

/** Tracks one timeline "step" card (researcher/critic/synthesizer) so later
 * events for the same node append into the same card instead of creating
 * duplicates — a node can loop (researcher retried by the critic), each
 * loop gets its own card keyed by (name, occurrence count). */
class Timeline {
  private root: HTMLElement;
  private openCards = new Map<NodeName, HTMLElement>();
  private occurrences = new Map<NodeName, number>();

  constructor(root: HTMLElement) {
    this.root = root;
  }

  clear(): void {
    this.root.innerHTML = "";
    this.openCards.clear();
    this.occurrences.clear();
  }

  private newCard(name: NodeName): HTMLElement {
    const count = (this.occurrences.get(name) ?? 0) + 1;
    this.occurrences.set(name, count);

    const card = el("li", `trace-step trace-step--${name} trace-step--active`);
    const header = el("div", "trace-step__header");
    header.appendChild(el("span", "trace-step__icon", NODE_ICON[name]));
    const label = NODE_LABEL[name] + (count > 1 ? ` (attempt ${count})` : "");
    header.appendChild(el("span", "trace-step__label", label));
    header.appendChild(el("span", "trace-step__status", "running…"));
    card.appendChild(header);
    card.appendChild(el("div", "trace-step__body"));

    this.root.appendChild(card);
    this.root.scrollTop = this.root.scrollHeight;
    return card;
  }

  onStepStarted(data: StepStartedData): void {
    const card = this.newCard(data.step);
    this.openCards.set(data.step, card);
  }

  private bodyOf(step: NodeName): HTMLElement {
    const card = this.openCards.get(step) ?? this.newCard(step);
    this.openCards.set(step, card);
    return card.querySelector(".trace-step__body") as HTMLElement;
  }

  onSubQuery(data: SubQueryData): void {
    const body = this.bodyOf("researcher");
    const row = el("div", "trace-row trace-row--query");
    row.appendChild(el("span", "trace-row__tag", `query ${data.index}`));
    row.appendChild(el("span", "trace-row__text", data.query));
    body.appendChild(row);
  }

  onSources(data: SourcesData): void {
    const body = this.bodyOf("researcher");
    const row = el("div", "trace-row trace-row--sources");
    const count = data.sources.length;
    let text = `retrieved ${count} source${count === 1 ? "" : "s"}`;
    if (data.low_confidence) text += " (low confidence)";
    row.appendChild(
      el("span", `trace-row__tag${data.low_confidence ? " trace-row__tag--warn" : ""}`, "sources")
    );
    row.appendChild(el("span", "trace-row__text", text));
    body.appendChild(row);
    if (data.error) {
      const errRow = el("div", "trace-row trace-row--error");
      errRow.appendChild(el("span", "trace-row__tag trace-row__tag--error", "error"));
      errRow.appendChild(el("span", "trace-row__text", data.error));
      body.appendChild(errRow);
    }
  }

  onCritique(data: CritiqueData): void {
    const body = this.bodyOf("critic");
    const row = el("div", "trace-row trace-row--critique");
    row.appendChild(
      el(
        "span",
        `trace-row__tag${data.needs_more ? " trace-row__tag--warn" : " trace-row__tag--ok"}`,
        data.needs_more ? "needs more" : "sufficient"
      )
    );
    const text = el("span", "trace-row__text");
    text.innerHTML = escapeHtml(data.critique || "(no critique text)");
    row.appendChild(text);
    body.appendChild(row);
  }

  onStepFinished(data: StepFinishedData): void {
    const card = this.openCards.get(data.step);
    if (!card) return;
    card.classList.remove("trace-step--active");
    card.classList.add("trace-step--done");
    const status = card.querySelector(".trace-step__status");
    if (status) status.textContent = "done";
    this.openCards.delete(data.step);
  }

  markError(message: string): void {
    const card = el("li", "trace-step trace-step--error");
    const header = el("div", "trace-step__header");
    header.appendChild(el("span", "trace-step__icon", "⚠️"));
    header.appendChild(el("span", "trace-step__label", "Error"));
    card.appendChild(header);
    const body = el("div", "trace-step__body");
    body.appendChild(el("p", "trace-row__text", message));
    card.appendChild(body);
    this.root.appendChild(card);
    this.root.scrollTop = this.root.scrollHeight;
  }

  dispatch(event: StreamEvent<EventData>): void {
    switch (event.type) {
      case "step_started":
        this.onStepStarted(event.data as StepStartedData);
        break;
      case "sub_query":
        this.onSubQuery(event.data as SubQueryData);
        break;
      case "sources":
        this.onSources(event.data as SourcesData);
        break;
      case "critique":
        this.onCritique(event.data as CritiqueData);
        break;
      case "step_finished":
        this.onStepFinished(event.data as StepFinishedData);
        break;
      default:
        break;
    }
  }
}

export function createTimeline(root: HTMLElement): Timeline {
  return new Timeline(root);
}

export function renderFinalAnswer(container: HTMLElement, result: ResultData): void {
  container.innerHTML = "";
  const answer = el("p", "answer__text");
  answer.innerHTML = escapeHtml(result.answer || "(no answer produced)").replace(/\n/g, "<br>");
  container.appendChild(answer);

  const meta = el("div", "answer__meta");
  meta.appendChild(el("span", "pill", `${result.loops} loop${result.loops === 1 ? "" : "s"}`));
  meta.appendChild(
    el("span", "pill", `${result.sources.length} source${result.sources.length === 1 ? "" : "s"}`)
  );
  if (result.error) {
    meta.appendChild(el("span", "pill pill--error", result.error));
  }
  container.appendChild(meta);

  if (result.critique) {
    const critique = el("div", "answer__critique");
    critique.appendChild(el("strong", undefined, "Final critique: "));
    critique.appendChild(document.createTextNode(result.critique));
    container.appendChild(critique);
  }
}
