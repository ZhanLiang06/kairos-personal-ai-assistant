import Card from "../../components/Card.jsx";
import { bare, displayMinor, minor, ratio } from "../../lib/format.js";

export default function Classification({ summary, filter, onFilter }) {
  const rows = summary.by_category.filter((row) => minor(row.expense) > 0);
  const leader = minor(rows[0]?.expense ?? { minor: 0 });

  if (rows.length === 0) {
    return (
      <Card title="by category" tick="var(--line-strong)">
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>
          Nothing recorded this month yet.
        </p>
      </Card>
    );
  }

  return (
    <Card
      title="by category"
      note="Ranked by spend, with the gap to the biggest. Select a row to filter the table."
      tick="var(--pace-fast)"
    >
      <ol>
        {rows.map((row, index) => {
          const amount = minor(row.expense);
          const selected = filter === row.category;
          const gap = leader - amount;

          return (
            <li key={row.category}>
              <button
                type="button"
                onClick={() => onFilter(selected ? "" : row.category)}
                aria-pressed={selected}
                className="grid w-full items-center gap-3 py-2 text-left"
                style={{
                  gridTemplateColumns: "1.4rem minmax(6rem, 9rem) 1fr auto",
                  borderBottom: "1px solid var(--line)",
                  background: selected ? "var(--surface-2)" : "transparent",
                }}
              >
                <span className="data text-[11px]" style={{ color: "var(--faint)" }}>
                  {index + 1}
                </span>

                <span className="truncate text-[14px]">
                  {row.emoji ? `${row.emoji} ` : ""}
                  {row.category}
                </span>

                <span className="flex items-center gap-2">
                  <span
                    className="h-[6px] origin-left"
                    style={{
                      width: `${ratio(amount, leader) * 100}%`,
                      background: index === 0 ? "var(--pace-fast)" : "var(--accent)",
                      opacity: index === 0 ? 1 : 0.55,
                      animation: "sweep 320ms var(--ease) both",
                    }}
                    aria-hidden="true"
                  />
                  {index > 0 && (
                    <span className="data shrink-0 text-[10px]" style={{ color: "var(--faint)" }}>
                      −{displayMinor(gap, row.expense.currency)}
                    </span>
                  )}
                </span>

                <span className="data text-right text-[12px]">{bare(row.expense)}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
