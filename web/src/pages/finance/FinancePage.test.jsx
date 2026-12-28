import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import * as api from "../../lib/api.js";
import { monthKey, monthLabel, shiftMonth } from "../../lib/format.js";
import { renderApp } from "../../testing.jsx";
import FinancePage from "./FinancePage.jsx";

vi.mock("../../lib/api.js");

const money = (minor) => ({
  minor,
  currency: "MYR",
  display: (minor / 100).toFixed(2),
  decimal: (minor / 100).toFixed(2),
});

const lunch = {
  code: "TXN-000001",
  direction: "expense",
  category: "Food",
  occurred_at: `${monthKey()}-01T12:30:00`,
  note: "nasi lemak",
  account: "Cash",
  amount: money(1250),
  base_amount: money(1250),
};

const overviewOf = (month, expense) => ({
  month,
  summary: {
    base_currency: "MYR",
    total_expense: money(expense),
    total_income: money(0),
    net: money(-expense),
    average_daily_expense: money(100),
    transaction_count: 1,
    daily_totals: [{ day: `${month}-01`, expense: money(expense) }],
    by_category: [{ category: "Food", emoji: "🍜", expense: money(expense) }],
  },
  comparison: null,
  categories: [{ name: "Food", emoji: "🍜" }],
  subcategories: [],
  accounts: [{ name: "Cash" }],
  budgets: [{ code: "BUD-001", category: "Food", limit: money(20000), spent: money(1250), remaining: money(18750), is_over: false }],
  auto_debits: [],
  goal: null,
});

const thisMonth = monthKey();
const lastMonth = shiftMonth(thisMonth, -1);

beforeEach(() => {
  window.matchMedia = () => ({ matches: true });
  api.getOverview.mockImplementation(async (month) => overviewOf(month, month === thisMonth ? 1250 : 9900));
  api.listTransactions.mockResolvedValue({ transactions: [lunch] });
  api.getReportSettings.mockRejectedValue(new Error("reports are off"));
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

test("shows the month's totals and transactions, and moves between months", async () => {
  renderApp(<FinancePage />);
  expect(await screen.findByText("nasi lemak")).toBeTruthy();
  expect(screen.getAllByText("MYR 12.50").length).toBeGreaterThan(0);

  fireEvent.click(screen.getByLabelText("Previous month"));
  expect(screen.getByText(monthLabel(lastMonth))).toBeTruthy();
  expect((await screen.findAllByText("MYR 99.00")).length).toBeGreaterThan(0);
  expect(api.listTransactions).toHaveBeenLastCalledWith(
    expect.objectContaining({ start: `${lastMonth}-01`, limit: 200 }),
  );
});

test("deleting asks first, then refreshes, and undo brings it back", async () => {
  renderApp(<FinancePage />);
  fireEvent.click(await screen.findByLabelText("Delete transaction TXN-000001"));
  expect(api.removeTransaction).not.toHaveBeenCalled();

  api.listTransactions.mockResolvedValue({ transactions: [] });
  fireEvent.click(screen.getByText("delete"));
  await waitFor(() => expect(screen.queryByText("nasi lemak")).toBeNull());
  expect(api.removeTransaction).toHaveBeenCalledWith("TXN-000001");

  api.listTransactions.mockResolvedValue({ transactions: [lunch] });
  fireEvent.click(await screen.findByText("undo"));
  expect(await screen.findByText("nasi lemak")).toBeTruthy();
  expect(api.restoreTransaction).toHaveBeenCalledWith("TXN-000001");
});

test("a failed deletion says why and keeps the row", async () => {
  api.removeTransaction.mockRejectedValue(new Error("couldn't reach the Kairos server"));
  renderApp(<FinancePage />);
  fireEvent.click(await screen.findByLabelText("Delete transaction TXN-000001"));
  fireEvent.click(screen.getByText("delete"));

  expect(await screen.findByText("couldn't reach the Kairos server")).toBeTruthy();
  expect(screen.getByText("nasi lemak")).toBeTruthy();
});

test("typing a search asks once, when the typing stops", async () => {
  renderApp(<FinancePage />);
  const search = await screen.findByLabelText("Search transactions");
  for (const text of ["n", "na", "nasi"]) fireEvent.change(search, { target: { value: text } });

  await waitFor(() =>
    expect(api.listTransactions).toHaveBeenLastCalledWith(expect.objectContaining({ search: "nasi" })),
  );
  expect(api.listTransactions).toHaveBeenCalledTimes(2);
});

test("a month that cannot be loaded shows the reason", async () => {
  api.getOverview.mockRejectedValue(new Error("the ledger is locked"));
  renderApp(<FinancePage />);
  expect((await screen.findByRole("alert")).textContent).toBe("the ledger is locked");
});
