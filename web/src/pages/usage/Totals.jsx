import Card from "../../components/Card.jsx";
import { whole, compact, usd, seconds, share, tokensOf } from "./format.js";

export default function Totals({ totals }) {
  const fresh = totals.input_tokens - totals.cached_tokens;
  const stats = [
    {
      label: "estimated cost",
      value: usd(totals.cost_nanos),
      note: totals.unpriced_calls > 0 ? `calls without a known price: ${whole(totals.unpriced_calls)}` : "at Google's paid price",
    },
    { label: "tokens", value: compact(tokensOf(totals)), note: `${whole(tokensOf(totals))} in and out` },
    {
      label: "input",
      value: compact(totals.input_tokens),
      note: `${whole(fresh)} new, ${whole(totals.cached_tokens)} cached (${share(totals.cached_tokens, totals.input_tokens)})`,
    },
    { label: "output", value: compact(totals.output_tokens), note: `${whole(totals.thinking_tokens)} of it thinking` },
    {
      label: "calls",
      value: whole(totals.calls),
      note: totals.errors > 0 ? `▲ ${whole(totals.errors)} failed` : "none failed",
      noteColor: totals.errors > 0 ? "var(--pace-over)" : undefined,
    },
    { label: "average call", value: seconds(totals.average_ms), note: "successful calls" },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6">
      {stats.map((stat) => (
        <Card key={stat.label} tick="var(--line-strong)">
          <p className="label">{stat.label}</p>
          <p className="display mt-1 text-[22px]">{stat.value}</p>
          <p className="data mt-1 text-[10px]" style={{ color: stat.noteColor ?? "var(--faint)" }}>{stat.note}</p>
        </Card>
      ))}
    </div>
  );
}
