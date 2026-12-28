import { useMemo } from "react";

import Card from "../../components/Card.jsx";
import { Input, Select } from "../../components/Field.jsx";
import { bare, displayMinor, longDay, minor, timeOfDay } from "../../lib/format.js";

/** Group a page of transactions into the days they happened on, in order. */
function byDay(rows) {
  const days = new Map();
  for (const row of rows) {
    const key = row.occurred_at.slice(0, 10);
    if (!days.has(key)) days.set(key, []);
    days.get(key).push(row);
  }
  return [...days.entries()];
}

function TransactionRow({ row, emoji, showAccount, onEdit, onDelete }) {
  const income = row.direction === "income";
  const converted = row.amount.currency !== row.base_amount.currency;

  return (
    <li
      className="tx-row grid items-center gap-3 py-2.5"
      style={{ gridTemplateColumns: "1.75rem minmax(0,1fr) auto auto" }}
    >
      <span
        className="grid h-7 w-7 shrink-0 place-items-center text-[14px]"
        style={{
          background: "var(--surface-2)",
          border: "1px solid var(--line)",
          color: "var(--muted)",
        }}
        aria-hidden="true"
      >
        {emoji || (income ? "↓" : "↑")}
      </span>

      <span className="min-w-0">
        <span className="flex items-baseline gap-1.5">
          <span className="truncate text-[14px]">{row.category}</span>
          {row.subcategory && (
            <span className="truncate text-[12px]" style={{ color: "var(--faint)" }}>
              / {row.subcategory}
            </span>
          )}
        </span>
        <span className="flex items-baseline gap-2">
          <span className="data shrink-0 text-[10px]" style={{ color: "var(--faint)" }}>
            {timeOfDay(row.occurred_at)}
          </span>
          {row.note && (
            <span className="truncate text-[12px]" style={{ color: "var(--muted)" }}>
              {row.note}
            </span>
          )}
          {showAccount && row.account && (
            <span className="data shrink-0 text-[10px]" style={{ color: "var(--faint)" }}>
              · {row.account}
            </span>
          )}
        </span>
      </span>

      <span className="text-right">
        <span
          className="data block text-[13px]"
          style={{ color: income ? "var(--pace-good)" : "var(--text)" }}
        >
          {income ? "+" : "−"}
          {bare(row.amount)}
        </span>
        {/* Only shown when the row was entered in another currency: otherwise
            it is the base currency the card header already names, repeated
            once per row. */}
        {converted && (
          <span className="data block text-[10px]" style={{ color: "var(--faint)" }}>
            {row.amount.currency} → {row.base_amount.currency} {bare(row.base_amount)}
          </span>
        )}
      </span>

      {/* Both actions sit in the same slot and share one reveal, so the row's
          width never depends on whether you are hovering it. */}
      <span className="tx-actions flex w-[4.5rem] shrink-0 justify-end gap-1">
        <button
          type="button"
          className="btn btn--sm"
          onClick={() => onEdit(row)}
          aria-label={`Edit transaction ${row.code}`}
        >
          edit
        </button>
        <button
          type="button"
          className="btn btn--sm"
          onClick={() => onDelete(row)}
          aria-label={`Delete transaction ${row.code}`}
          style={{ color: "var(--pace-over)" }}
        >
          ✕
        </button>
      </span>
    </li>
  );
}

export default function TransactionList({
  rows,
  loading,
  search,
  onSearch,
  filter,
  onFilter,
  categories,
  onEdit,
  onDelete,
  onAdd,
}) {
  const emojiFor = useMemo(() => {
    const lookup = new Map(categories.map((item) => [item.name, item.emoji]));
    return (name) => lookup.get(name) ?? "";
  }, [categories]);

  const groups = useMemo(() => byDay(rows), [rows]);

  // Naming the account on every row is only informative when there is more
  // than one in play; otherwise it is the same word thirty-four times.
  const showAccount = useMemo(
    () => new Set(rows.map((row) => row.account)).size > 1,
    [rows],
  );

  return (
    <Card
      title="transactions"
      note={
        rows.length > 0
          ? `${rows.length} shown · ${
              window.matchMedia("(hover: hover)").matches ? "hover" : "tap edit on"
            } a row to edit or delete it`
          : undefined
      }
      tick="var(--line-strong)"
      action={
        <div className="flex flex-wrap gap-2">
          <Input
            type="search"
            className="control--sm data"
            value={search}
            onChange={(e) => onSearch(e.target.value)}
            placeholder="Search note or code"
            aria-label="Search transactions"
            style={{ width: "11rem" }}
          />
          <Select
            className="control--sm"
            value={filter}
            onChange={(e) => onFilter(e.target.value)}
            aria-label="Filter by category"
            style={{ width: "9rem" }}
          >
            <option value="">All categories</option>
            {categories.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
              </option>
            ))}
          </Select>
        </div>
      }
    >
      {loading ? (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>
          Loading…
        </p>
      ) : rows.length === 0 ? (
        <div className="py-6 text-center">
          <p className="text-[14px]" style={{ color: "var(--muted)" }}>
            {search || filter ? "Nothing matches those filters." : "No transactions this month yet."}
          </p>
          <button type="button" className="btn btn--accent mt-3" onClick={onAdd}>
            add one
          </button>
          <p className="data mt-2 text-[10px]" style={{ color: "var(--faint)" }}>
            or just tell the assistant what you spent
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {groups.map(([day, entries]) => (
            <div key={day}>
              <div
                className="mb-1 flex items-baseline justify-between border-b pb-1"
                style={{ borderColor: "var(--line-strong)" }}
              >
                <span className="label" style={{ color: "var(--muted)" }}>
                  {longDay(day)}
                </span>
                <span className="data text-[11px]" style={{ color: "var(--faint)" }}>
                  {displayMinor(dayExpense(entries), entries[0].base_amount.currency)}
                </span>
              </div>

              <ul>
                {entries.map((row) => (
                  <TransactionRow
                    key={row.code}
                    row={row}
                    emoji={emojiFor(row.category)}
                    showAccount={showAccount}
                    onEdit={onEdit}
                    onDelete={onDelete}
                  />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

/** What a day's expenses came to. Summed in base currency, because a day can
    hold rows entered in more than one and those cannot simply be added. */
function dayExpense(entries) {
  return entries
    .filter((row) => row.direction !== "income")
    .reduce((sum, row) => sum + minor(row.base_amount), 0);
}
