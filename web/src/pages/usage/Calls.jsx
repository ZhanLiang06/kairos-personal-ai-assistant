import { useEffect, useRef } from "react";

import Card from "../../components/Card.jsx";
import { FEATURE, Swatch } from "./features.jsx";
import { whole, usd, seconds, clock, day } from "./format.js";
import Table from "./Table.jsx";

export default function Calls({ calls, more, onMore, nameOf, range }) {
  // Rows that arrive while the page is open slide in; the first load doesn't.
  const newest = useRef(null);
  const before = newest.current;
  useEffect(() => {
    newest.current = Math.max(newest.current ?? 0, calls[0]?.id ?? 0);
  }, [calls]);

  return (
    <Card
      title="every call"
      note="Newest first. Calls with the same reply code were steps of one chat answer."
      tick="var(--line-strong)"
    >
      {calls.length === 0 ? (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>No model calls in this period.</p>
      ) : (
        <Table
          left={5}
          head={["time", "user", "for", "reply", "result", "input", "cached", "output", "thinking", "took", "cost"]}
          rows={calls.map((call) => ({
            key: call.id,
            fresh: before != null && call.id > before,
            title: call.model,
            cells: [
              <span key="time" className="data text-[11px]">
                {range === "today" ? "" : `${day(call.created_at)} `}{clock(call.created_at)}
              </span>,
              nameOf(call.user_id),
              <span key="for" className="inline-flex items-center gap-1.5">
                <Swatch feature={call.feature} />
                {FEATURE[call.feature]?.label ?? call.feature}
              </span>,
              <span key="reply" className="data text-[11px]" style={{ color: "var(--faint)" }}>{call.run_id?.slice(0, 4) ?? "—"}</span>,
              call.status === "ok" ? "ok" : (
                <span key="result" style={{ color: "var(--pace-over)" }}>✕ {call.error}</span>
              ),
              whole(call.input_tokens),
              whole(call.cached_tokens),
              whole(call.output_tokens),
              whole(call.thinking_tokens),
              seconds(call.duration_ms),
              usd(call.cost_nanos),
            ],
          }))}
        />
      )}
      {more && (
        <button type="button" className="btn btn--sm mt-3" onClick={onMore}>show more</button>
      )}
    </Card>
  );
}
