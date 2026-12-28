import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { getUsage } from "../../lib/api.js";
import { renderApp } from "../../testing.jsx";
import UsagePage from "./UsagePage.jsx";

vi.mock("../../lib/api.js");

const sums = {
  calls: 1,
  errors: 0,
  input_tokens: 1000,
  cached_tokens: 200,
  output_tokens: 234,
  thinking_tokens: 30,
  cost_nanos: 5_000_000,
  unpriced_calls: 0,
};

const call = {
  ...sums,
  id: 1,
  created_at: "2026-12-28T01:00:00.000+00:00",
  user_id: "u1",
  feature: "chat",
  model: "gemini",
  status: "ok",
  run_id: "abcdef",
  duration_ms: 1500,
};

const usageFor = ({ range, limit }) => ({
  range,
  as_of: "2026-12-28T01:00:05+00:00",
  users: [{ id: "u1", name: "Aina" }],
  running: [],
  totals: { ...sums, average_ms: 1500 },
  buckets: [{ key: "2026-12-28", features: { chat: { tokens: 1234, cost_nanos: 5_000_000 } } }],
  by_feature: [{ ...sums, key: "chat" }],
  by_user: [{ ...sums, key: "u1" }],
  by_model: [{ ...sums, key: "gemini" }],
  calls: [call],
  more_calls: limit < 100,
  prices: { gemini: { input: 1, cached: 0.1, output: 2 } },
});

beforeEach(() => getUsage.mockImplementation(async (filters) => usageFor(filters)));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

test("shows the totals and each call", async () => {
  renderApp(<UsagePage />);
  expect(await screen.findByText("1,234 in and out")).toBeTruthy();
  expect(screen.getAllByText("Aina").length).toBeGreaterThan(1);
  expect(screen.getByText("tokens over time")).toBeTruthy();
});

test("show more asks for more calls, and a new period starts over", async () => {
  renderApp(<UsagePage />);
  fireEvent.click(await screen.findByText("show more"));
  await vi.waitFor(() => expect(getUsage).toHaveBeenLastCalledWith(expect.objectContaining({ limit: 150 })));

  fireEvent.click(screen.getByText("7 days"));
  await vi.waitFor(() =>
    expect(getUsage).toHaveBeenLastCalledWith({ range: "7d", user: "", feature: "", limit: 50 }),
  );
});

test("a failed refresh says so", async () => {
  getUsage.mockRejectedValue(new Error("the server is restarting"));
  renderApp(<UsagePage />);
  expect(await screen.findByText("not updating: the server is restarting")).toBeTruthy();
});
