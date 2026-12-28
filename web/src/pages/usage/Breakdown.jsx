import Card from "../../components/Card.jsx";
import { whole, usd, share, tokensOf } from "./format.js";
import Table from "./Table.jsx";

export default function Breakdown({ title, note, rows, labelOf, total }) {
  return (
    <Card title={title} note={note} tick="var(--line-strong)">
      {rows.length === 0 ? (
        <p className="text-[13px]" style={{ color: "var(--faint)" }}>Nothing in this period.</p>
      ) : (
        <Table
          head={[title.replace("by ", ""), "share", "calls", "input", "cached", "output", "thinking", "cost"]}
          rows={rows.map((row) => ({
            key: row.key ?? "none",
            cells: [
              labelOf(row.key),
              share(tokensOf(row), total),
              whole(row.calls),
              whole(row.input_tokens),
              whole(row.cached_tokens),
              whole(row.output_tokens),
              whole(row.thinking_tokens),
              row.unpriced_calls === row.calls ? "—" : usd(row.cost_nanos),
            ],
          }))}
        />
      )}
    </Card>
  );
}
