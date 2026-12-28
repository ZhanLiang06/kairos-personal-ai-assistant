import { useState } from "react";

import { createAutoDebit, updateAutoDebit } from "../../lib/api.js";
import { localDateTimeValue } from "../../lib/format.js";
import { Field } from "../../components/Field.jsx";
import FormSheet from "../../components/FormSheet.jsx";

/**
 * Sets up an auto debit, or changes one from its next date on.
 *
 * Mounted only while open, so the draft always starts from the row clicked.
 * Like TransactionDialog, an edit sends only what changed: an omitted field is
 * left alone, and an explicit null removes the deadline or subcategory.
 */

const FREQUENCIES = [
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
  { value: "yearly", label: "Yearly" },
];

const NULLABLE = new Set(["end_on", "subcategory"]);

function draftFrom(item, currency, today) {
  return {
    name: item?.name ?? "",
    amount: item?.amount.decimal ?? "",
    currency: item?.amount.currency ?? currency,
    frequency: item?.frequency ?? "monthly",
    start_on: item?.start_on ?? today,
    end_on: item?.end_on ?? "",
    category: item?.category ?? "",
    subcategory: item?.subcategory ?? "",
    account: item?.account ?? "",
  };
}

export default function AutoDebitDialog({ item, overview, onClose, onSaved }) {
  const today = localDateTimeValue().slice(0, 10);
  const [original] = useState(() => draftFrom(item, overview.summary.base_currency, today));
  const [draft, setDraft] = useState(original);
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);

  const subcategories = overview.subcategories.filter((entry) => entry.category === draft.category);

  const set = (key) => (event) => {
    const { value } = event.target;
    setDraft((current) => ({
      ...current,
      [key]: value,
      // A subcategory only means anything under its own parent.
      ...(key === "category" ? { subcategory: "" } : {}),
    }));
  };

  async function submit(event) {
    event.preventDefault();
    setError(null);

    const payload = {};
    for (const [key, value] of Object.entries(draft)) {
      if (item && value === original[key]) continue;
      if (value !== "") payload[key] = key === "currency" ? value.toUpperCase() : value;
      else if (item && NULLABLE.has(key)) payload[key] = null;
    }
    if (item && Object.keys(payload).length === 0) {
      onClose();
      return;
    }

    setSaving(true);
    try {
      const saved = item ? await updateAutoDebit(item.code, payload) : await createAutoDebit(payload);
      onSaved(saved, item ? "edit" : "create");
    } catch (failure) {
      setError(failure.message);
      setSaving(false);
    }
  }

  const startHint =
    draft.start_on === original.start_on && item
      ? undefined
      : draft.start_on < today
        ? "earlier dates aren't recorded, only from today on"
        : draft.start_on === today
          ? "today's debit is recorded right away"
          : undefined;

  return (
    <FormSheet
      title={item ? "Edit auto debit" : "New auto debit"}
      note={item ? `${item.code} · changes apply from the next debit` : "recorded for you on every due date"}
      tick={item ? "var(--pace-fast)" : "var(--accent)"}
      onClose={onClose}
    >
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="name" wide>
          <input
            className="control"
            value={draft.name}
            onChange={set("name")}
            maxLength={80}
            placeholder="Netflix, car loan, insurance"
            required
          />
        </Field>

        <Field label="amount">
          <input
            className="control data"
            value={draft.amount}
            onChange={set("amount")}
            inputMode="decimal"
            placeholder="55.00"
            required
          />
        </Field>

        <Field label="currency">
          <input
            className="control data"
            value={draft.currency}
            onChange={set("currency")}
            minLength={3}
            maxLength={3}
            style={{ textTransform: "uppercase" }}
            required
          />
        </Field>

        <Field label="repeats" wide>
          <select className="control" value={draft.frequency} onChange={set("frequency")}>
            {FREQUENCIES.map((entry) => (
              <option key={entry.value} value={entry.value}>
                {entry.label}
              </option>
            ))}
          </select>
        </Field>

        <Field label="first debit" hint={startHint}>
          <input
            type="date"
            className="control data"
            value={draft.start_on}
            onChange={set("start_on")}
            required
          />
        </Field>

        <Field label="deadline" hint={draft.end_on ? "no debit after this date" : "empty means no deadline"}>
          <input
            type="date"
            className="control data"
            value={draft.end_on}
            onChange={set("end_on")}
            min={draft.start_on}
          />
        </Field>

        <Field label="category">
          <select className="control" value={draft.category} onChange={set("category")} required>
            <option value="">Choose one</option>
            {overview.categories.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.emoji ? `${entry.emoji} ` : ""}
                {entry.name}
              </option>
            ))}
          </select>
        </Field>

        <Field label="subcategory">
          <select
            className="control"
            value={draft.subcategory}
            onChange={set("subcategory")}
            disabled={subcategories.length === 0}
          >
            <option value="">None</option>
            {subcategories.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.name}
              </option>
            ))}
          </select>
        </Field>

        <Field label="account" wide>
          <select className="control" value={draft.account} onChange={set("account")}>
            {!item && <option value="">Default</option>}
            {overview.accounts.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.name}
              </option>
            ))}
          </select>
        </Field>

        {error && (
          <p className="data sm:col-span-2 text-[11px]" style={{ color: "var(--pace-over)" }} role="alert">
            {error}
          </p>
        )}

        <div className="mt-1 flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn" onClick={onClose}>
            cancel
          </button>
          <button type="submit" className="btn btn--accent" disabled={saving}>
            {saving ? "saving…" : item ? "save changes" : "set up"}
          </button>
        </div>
      </form>
    </FormSheet>
  );
}
