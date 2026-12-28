import { useEffect, useState } from "react";

import Card from "../../components/Card.jsx";
import { FEATURE, Swatch } from "./features.jsx";
import { seconds } from "./format.js";

export default function Running({ running, nameOf }) {
  const [now, setNow] = useState(Date.now());
  const busy = running.length > 0;

  useEffect(() => {
    if (!busy) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [busy]);

  return (
    <Card title="running now" tick={busy ? "var(--pace-good)" : "var(--line-strong)"}>
      {busy ? (
        <ul className="space-y-1.5" aria-live="polite">
          {running.map((call) => (
            <li key={`${call.started_at}-${call.user_id}-${call.feature}`} className="flex items-center gap-2 text-[13px]">
              <Swatch feature={call.feature} />
              <span className="truncate">
                {nameOf(call.user_id)} · {FEATURE[call.feature]?.label ?? call.feature}
              </span>
              <span className="data ml-auto shrink-0 text-[11px]" style={{ color: "var(--muted)" }}>
                {seconds(Math.max(0, Math.round((now - new Date(call.started_at)) / 500) * 500))}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>
          No model calls right now. They appear here as they start.
        </p>
      )}
    </Card>
  );
}
