import Card from "../../components/Card.jsx";
import { display, fullDate } from "../../lib/format.js";

export default function AutoDebits({ items, onAdd, onEdit, onRemove }) {
  return (
    <Card
      title="auto debits"
      note="Payments that repeat by themselves, recorded here on their date. No money is moved."
      tick="var(--accent)"
      action={
        <button type="button" className="btn" onClick={onAdd}>
          add auto debit
        </button>
      }
    >
      {items.length === 0 ? (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>
          None yet. Add a subscription or a loan and it records itself.
        </p>
      ) : (
        <ul>
          {items.map((item) => (
            <li
              key={item.code}
              className="py-2.5"
              style={{ borderBottom: "1px solid var(--line)", opacity: item.is_ended ? 0.6 : 1 }}
            >
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate text-[14px]">
                  {item.category_emoji ? `${item.category_emoji} ` : ""}
                  {item.name}
                </span>
                <span className="data shrink-0 text-[12px]">
                  {display(item.amount)}{" "}
                  <span style={{ color: "var(--faint)" }}>{item.frequency}</span>
                </span>
              </div>

              <div className="mt-1 flex items-center justify-between gap-3">
                <span className="data text-[10px]" style={{ color: "var(--faint)" }}>
                  {item.is_ended ? "ended" : `next ${fullDate(item.next_due_on)}`}
                  {" · "}
                  {item.end_on
                    ? `${item.is_ended ? "deadline was" : "until"} ${fullDate(item.end_on)}`
                    : "no deadline"}
                </span>
                <span className="flex shrink-0 gap-1">
                  <button
                    type="button"
                    className="btn btn--sm"
                    onClick={() => onEdit(item)}
                    aria-label={`Edit auto debit ${item.name}`}
                  >
                    edit
                  </button>
                  <button
                    type="button"
                    className="btn btn--sm"
                    onClick={() => onRemove(item)}
                    aria-label={`Remove auto debit ${item.name}`}
                    style={{ color: "var(--pace-over)" }}
                  >
                    ✕
                  </button>
                </span>
              </div>

              {item.last_error && (
                <p className="mt-1 text-[12px]" style={{ color: "var(--pace-warn)" }}>
                  Not recorded yet, will retry: {item.last_error}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
