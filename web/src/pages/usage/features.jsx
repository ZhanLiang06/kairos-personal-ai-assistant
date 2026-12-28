/* What a model call was for. The order is fixed and so is each one's colour,
   so filtering never repaints what is left. */
export const FEATURES = [
  { id: "chat", label: "chat", color: "var(--series-1)", about: "answering messages, one call per step" },
  { id: "image", label: "images", color: "var(--series-2)", about: "reading an attached image" },
  { id: "title", label: "titles", color: "var(--series-3)", about: "naming a new thread" },
  { id: "finance", label: "finance", color: "var(--series-4)", about: "report text and Explain this month" },
];
export const FEATURE = Object.fromEntries(FEATURES.map((feature) => [feature.id, feature]));

/** The colour of a feature, wherever it is named. */
export const Swatch = ({ feature }) => (
  <span
    className="inline-block h-2 w-2 shrink-0"
    style={{ background: FEATURE[feature]?.color ?? "var(--line-strong)" }}
    aria-hidden="true"
  />
);
