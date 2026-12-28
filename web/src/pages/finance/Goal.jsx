import { useEffect, useState } from "react";

import Card from "../../components/Card.jsx";
import { Field, Input } from "../../components/Field.jsx";
import { setGoal } from "../../lib/api.js";
import { display, displayMinor, minor, ratio } from "../../lib/format.js";

export default function Goal({ goal, summary, month, onChanged }) {
  const [income, setIncome] = useState("");
  const [savings, setSavings] = useState("");
  const [notes, setNotes] = useState("");
  const [saved, setSaved] = useState(false);

  // Keyed on the saved values, not the object: every refresh (including one
  // from another device) brings a new object, and resetting on that would
  // wipe whatever is being typed here.
  const savedKey = JSON.stringify([
    goal?.target_income?.decimal,
    goal?.target_savings?.decimal,
    goal?.notes,
  ]);
  useEffect(() => {
    setIncome(goal?.target_income?.decimal ?? "");
    setSavings(goal?.target_savings?.decimal ?? "");
    setNotes(goal?.notes ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey]);

  async function save(event) {
    event.preventDefault();
    await setGoal({
      month,
      target_income: income || null,
      target_savings: savings || null,
      notes: notes || null,
    }).catch(() => {});
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
    onChanged();
  }

  const savedSoFar = minor(summary.net);
  const target = minor(goal?.target_savings);

  return (
    <Card title="monthly goal" tick="var(--pace-good)">
      {target > 0 && (
        <p className="data mb-3 text-[12px]">
          {displayMinor(savedSoFar, summary.base_currency)} of{" "}
          {display(goal.target_savings)} saved
          <span
            style={{ color: savedSoFar >= target ? "var(--pace-good)" : "var(--pace-warn)" }}
          >
            {" "}
            · {Math.round(ratio(savedSoFar, target) * 100)}%
          </span>
        </p>
      )}

      <form onSubmit={save} className="grid gap-3 sm:grid-cols-2">
        <Field label="income target">
          <Input value={income} onChange={(e) => setIncome(e.target.value)} inputMode="decimal" placeholder="optional" />
        </Field>
        <Field label="savings target">
          <Input value={savings} onChange={(e) => setSavings(e.target.value)} inputMode="decimal" placeholder="optional" />
        </Field>
        <Field label="notes" wide>
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="optional" />
        </Field>
        <div className="sm:col-span-2">
          <button type="submit" className="btn btn--accent">
            {saved ? "saved" : "save goal"}
          </button>
        </div>
      </form>
    </Card>
  );
}
