import { useQuery } from "@tanstack/react-query";

import { getToday, listTransactions } from "./api.js";
import { displayMinor, localDateTimeValue, monthKey } from "./format.js";
import { useOverview } from "./queries.js";

/** What was spent in the last seven days, ready to show. */
async function getWeekSpend() {
  // Its own window: a week straddles months, so it cannot be sliced out of the
  // month's daily totals.
  const start = new Date();
  start.setDate(start.getDate() - 6);
  const day = (date) => localDateTimeValue(date).slice(0, 10);

  const page = await listTransactions({ start: day(start), end: day(new Date()), limit: 500 });
  const expenses = page.transactions.filter((item) => item.direction === "expense");
  const total = expenses.reduce((sum, item) => sum + item.base_amount.minor, 0);
  return displayMinor(total, expenses[0]?.base_amount.currency ?? "MYR");
}

/** What the landing tiles and the retracted header rail show. */
export function useContextData() {
  const today = useQuery({ queryKey: ["calendar", "today"], queryFn: getToday });
  const overview = useOverview(monthKey());
  const weekSpend = useQuery({ queryKey: ["finance", "week-spend"], queryFn: getWeekSpend });

  return {
    today: today.data,
    todayError: today.isError,
    overview: overview.data,
    overviewError: overview.isError,
    weekSpend: weekSpend.data,
  };
}
