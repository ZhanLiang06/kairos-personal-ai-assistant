import { expect, test } from "vitest";

import { argSummary, rankSteps, stepsFromEvents, stepsFromHistory } from "./trace.js";

const requested = (id, step_ms) => ({
  code: "tool_call_requested",
  tool_name: "search_notes",
  tool_call_id: id,
  tool_args: { query: id },
  step_ms,
});
const received = (id, step_ms) => ({
  code: "tool_result_received",
  tool_name: "search_notes",
  tool_call_id: id,
  result: `found ${id}`,
  step_ms,
});

test("two calls to the same tool each get their own result", () => {
  const steps = stepsFromEvents([requested("a", 10), requested("b", 0), received("b", 5), received("a", 20)]);

  expect(steps.map((step) => [step.args.query, step.result, step.ms])).toEqual([
    ["a", "found a", 30],
    ["b", "found b", 5],
  ]);
});

test("a call still running has no time yet", () => {
  const [step] = rankSteps(stepsFromEvents([requested("a", 10)]));
  expect(step).toMatchObject({ done: false, ms: null, pace: "live" });
});

test("a stored thread pairs calls with results but shows no times", () => {
  const steps = stepsFromHistory([
    { event_type: "tool_call", tool_name: "search_notes", tool_call_id: "a", tool_args_json: '{"query":"x"}' },
    { event_type: "tool_result", tool_name: "search_notes", tool_call_id: "a", tool_result: "one note" },
  ]);
  expect(steps).toHaveLength(1);
  expect(steps[0]).toMatchObject({ name: "search notes", args: { query: "x" }, result: "one note", ms: null });
});

test("the fastest step is ranked first and the slowest fills the bar", () => {
  const ranked = rankSteps([1, 5, 30].map((ms) => ({ done: true, ms })));
  expect(ranked.map((step) => step.pace)).toEqual(["fast", "good", "warn"]);
  expect(ranked[2].share).toBe(1);
});

test("arguments are summed up on one line", () => {
  expect(argSummary({ query: "a\nb", limit: 5, tags: [1, 2] })).toBe("query=a b  limit=5  tags=[2]");
  expect(argSummary({})).toBe("no arguments");
});
