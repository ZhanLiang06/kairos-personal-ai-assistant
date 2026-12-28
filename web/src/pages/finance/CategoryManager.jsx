import { useState } from "react";

import Card from "../../components/Card.jsx";
import { Field, Input } from "../../components/Field.jsx";
import { createCategory, updateCategory } from "../../lib/api.js";

export default function CategoryManager({ categories, onChanged }) {
  const [name, setName] = useState("");
  const [emoji, setEmoji] = useState("");
  const [editing, setEditing] = useState(null);
  const [draft, setDraft] = useState("");

  async function add(event) {
    event.preventDefault();
    await createCategory({ name, emoji: emoji || null }).catch(() => {});
    setName("");
    setEmoji("");
    onChanged();
  }

  async function rename(original) {
    if (draft && draft !== original) {
      await updateCategory(original, { new_name: draft }).catch(() => {});
      onChanged();
    }
    setEditing(null);
  }

  return (
    <Card
      title="categories"
      note="Renaming updates every past transaction, so history stays together."
      tick="var(--line-strong)"
    >
      <ul className="mb-4 flex flex-wrap gap-2">
        {categories.map((item) => (
          <li key={item.name}>
            {editing === item.name ? (
              <Input
                autoFocus
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => rename(item.name)}
                onKeyDown={(e) => e.key === "Enter" && rename(item.name)}
                style={{ width: "9rem", padding: "0.3rem 0.5rem" }}
              />
            ) : (
              <button
                type="button"
                className="btn"
                style={{ textTransform: "none", letterSpacing: 0 }}
                onClick={() => {
                  setEditing(item.name);
                  setDraft(item.name);
                }}
              >
                {item.emoji ? `${item.emoji} ` : ""}
                {item.name}
              </button>
            )}
          </li>
        ))}
      </ul>

      <form onSubmit={add} className="grid gap-3 sm:grid-cols-2">
        <Field label="new category">
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" required />
        </Field>
        <Field label="emoji">
          <Input value={emoji} onChange={(e) => setEmoji(e.target.value)} maxLength={4} placeholder="optional" />
        </Field>
        <div className="sm:col-span-2">
          <button type="submit" className="btn btn--accent">
            add category
          </button>
        </div>
      </form>
    </Card>
  );
}
