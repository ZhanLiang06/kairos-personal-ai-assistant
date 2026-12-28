import Card from "../../components/Card.jsx";
import { display, minor } from "../../lib/format.js";

export default function StatRow({ summary, comparison }) {
  const changePercent = comparison?.expense_change_percent;
  const delta = minor(comparison?.expense_delta);
  const deltaColor = delta > 0 ? "var(--pace-warn)" : delta < 0 ? "var(--pace-good)" : "var(--faint)";

  const stats = [
    {
      label: "expense",
      value: display(summary.total_expense),
      note:
        changePercent != null ? (
          <span style={{ color: deltaColor }}>
            {delta > 0 ? "▲" : delta < 0 ? "▼" : "="} {Math.abs(Number(changePercent)).toFixed(1)}% on
            last month
          </span>
        ) : null,
    },
    { label: "income", value: display(summary.total_income) },
    {
      label: "net",
      value: display(summary.net),
      note: (
        <span style={{ color: minor(summary.net) >= 0 ? "var(--pace-good)" : "var(--pace-over)" }}>
          {minor(summary.net) >= 0 ? "saved" : "overspent"}
        </span>
      ),
    },
    {
      label: "per day",
      value: display(summary.average_daily_expense),
      note: `${summary.transaction_count} transactions`,
    },
  ];

  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {stats.map((stat) => (
        <Card key={stat.label} tick="var(--line-strong)">
          <p className="label">{stat.label}</p>
          <p className="display mt-1 text-[26px]">{stat.value}</p>
          {stat.note && (
            <p className="data mt-1 text-[10px]" style={{ color: "var(--faint)" }}>
              {stat.note}
            </p>
          )}
        </Card>
      ))}
    </div>
  );
}
