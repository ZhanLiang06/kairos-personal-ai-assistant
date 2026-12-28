import { useState } from "react";

import Card from "../../components/Card.jsx";
import { Field, Input, Select } from "../../components/Field.jsx";
import { setBudget } from "../../lib/api.js";
import { bare, minor, monthProgress, ratio } from "../../lib/format.js";

export default function Budgets({ budgets, categories, month, onChanged, onRemove }) {
  const [adding, setAdding] = useState(false);
  const [category, setCategory] = useState("");
  const [limit, setLimit] = useState("");
  const [error, setError] = useState(null);

  const through = monthProgress(month);

  async function save(event) {
    event.preventDefault();
    setError(null);
    try {
      await setBudget({ month, category, limit });
      setAdding(false);
      setCategory("");
      setLimit("");
      onChanged();
    } catch (failure) {
      setError(failure.message);
    }
  }

  return (
    <Card
      title="budgets"
      note="The tick marks how far through the month you are."
      tick="var(--pace-warn)"
      action={
        <button type="button" className="btn" onClick={() => setAdding((value) => !value)}>
          {adding ? "cancel" : "set a budget"}
        </button>
      }
    >
      {adding && (
        <form onSubmit={save} className="mb-4 grid gap-3 sm:grid-cols-2">
          <Field label="category">
            <Select value={category} onChange={(e) => setCategory(e.target.value)} required>
              <option value="">Choose one</option>
              {categories.map((item) => (
                <option key={item.name} value={item.name}>
                  {item.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="monthly limit">
            <Input
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              inputMode="decimal"
              placeholder="200.00"
              required
            />
          </Field>
          <div className="sm:col-span-2">
            <button type="submit" className="btn btn--accent">
              save budget
            </button>
            {error && (
              <span className="data ml-3 text-[11px]" style={{ color: "var(--pace-over)" }}>
                {error}
              </span>
            )}
          </div>
        </form>
      )}

      {budgets.length === 0 ? (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>
          No budgets yet. Set one and this becomes a pace reading.
        </p>
      ) : (
        <ul className="space-y-3">
          {budgets.map((budget) => {
            const used = ratio(minor(budget.spent), minor(budget.limit));
            const color = budget.is_over
              ? "var(--pace-over)"
              : used > through
                ? "var(--pace-warn)"
                : "var(--pace-good)";

            return (
              <li key={budget.category}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[14px]">
                    {budget.category_emoji ? `${budget.category_emoji} ` : ""}
                    {budget.category}
                  </span>
                  <span className="data text-[11px]" style={{ color }}>
                    {bare(budget.spent)} / {bare(budget.limit)}
                  </span>
                </div>

                <div className="relative mt-1.5 h-1.5" style={{ background: "var(--surface-2)" }}>
                  <div
                    className="absolute inset-y-0 left-0"
                    style={{ width: `${Math.min(used, 1) * 100}%`, background: color }}
                  />
                  <div
                    className="absolute inset-y-[-3px] w-px"
                    style={{ left: `${through * 100}%`, background: "var(--text)", opacity: 0.65 }}
                    aria-hidden="true"
                  />
                </div>

                <div className="mt-1 flex items-baseline justify-between">
                  <span className="data text-[10px]" style={{ color: "var(--faint)" }}>
                    {budget.is_over ? "over by" : "left"} {bare(budget.remaining).replace("-", "")}
                  </span>
                  <button
                    type="button"
                    className="data text-[10px]"
                    style={{ color: "var(--faint)" }}
                    onClick={() => onRemove(budget)}
                  >
                    remove
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
