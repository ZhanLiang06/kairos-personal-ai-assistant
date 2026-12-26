import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { getUsage } from "../lib/api.js";
import { useLiveUpdates } from "../lib/live.js";

/* What a model call was for. The order is fixed and so is each one's colour,
   so filtering never repaints what is left. */
const FEATURES = [
  { id: "chat", label: "chat", color: "var(--series-1)", about: "answering messages, one call per step" },
  { id: "image", label: "images", color: "var(--series-2)", about: "reading an attached image" },
  { id: "title", label: "titles", color: "var(--series-3)", about: "naming a new thread" },
  { id: "finance", label: "finance", color: "var(--series-4)", about: "report text and Explain this month" },
];
const FEATURE = Object.fromEntries(FEATURES.map((feature) => [feature.id, feature]));

const RANGES = [
  { id: "today", label: "today" },
  { id: "7d", label: "7 days" },
  { id: "30d", label: "30 days" },
  { id: "90d", label: "90 days" },
];

const PAGE = 50;
const MAX_CALLS = 500;
// Announcements cover this API process. The report emails run in another one,
// so a slow poll picks those up.
const POLL_MS = 30_000;

/* --- formatting ----------------------------------------------------------- */

const whole = (value) => Math.round(value).toLocaleString("en-GB");

function compact(value) {
  if (value < 10_000) return whole(value);
  return new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

/** Calls cost fractions of a cent, so small amounts keep enough digits to differ. */
function usd(nanos) {
  if (nanos == null) return "—";
  const dollars = nanos / 1e9;
  if (dollars === 0) return "$0";
  if (dollars < 0.000001) return "<$0.000001";
  if (dollars < 0.01) return `$${dollars.toFixed(6)}`;
  return `$${dollars.toFixed(dollars < 1 ? 4 : 2)}`;
}

const seconds = (ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);
const share = (part, total) => (total > 0 ? `${Math.round((part / total) * 100)}%` : "0%");
const tokensOf = (row) => row.input_tokens + row.output_tokens;

// Every time on this page is Malaysian, matching the server's day boundaries.
const ZONE = "Asia/Kuala_Lumpur";
const clock = (iso) => new Date(iso).toLocaleTimeString("en-GB", { timeZone: ZONE });
const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { timeZone: ZONE, day: "2-digit", month: "short" });

function bucketLabel(key) {
  if (key.includes("T")) return `${key.slice(11, 13)}:00`;
  return day(`${key}T12:00:00+08:00`);
}

/** The next round number up, so the axis ends somewhere readable. */
function niceCeiling(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 4, 5, 10].map((step) => step * power).find((step) => step >= value * 0.9999);
}

/* --- pieces --------------------------------------------------------------- */

function Card({ title, note, action, children, tick, className = "" }) {
  return (
    <section
      className={`panel ${tick ? "panel--ticked" : ""} p-4 ${className}`}
      style={tick ? { "--tick": tick } : undefined}
    >
      {title && (
        <header className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="label">{title}</h2>
            {note && <p className="mt-1 text-[12px]" style={{ color: "var(--faint)" }}>{note}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

const Swatch = ({ feature }) => (
  <span
    className="inline-block h-2 w-2 shrink-0"
    style={{ background: FEATURE[feature]?.color ?? "var(--line-strong)" }}
    aria-hidden="true"
  />
);

function Seg({ label, options, value, onChange }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.id} type="button" aria-pressed={option.id === value} onClick={() => onChange(option.id)}>
          {option.label}
        </button>
      ))}
    </div>
  );
}

function Running({ running, nameOf }) {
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

function Totals({ totals }) {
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

function OverTime({ buckets, range }) {
  const [measure, setMeasure] = useState("tokens");
  const [hover, setHover] = useState(null);

  const field = measure === "cost" ? "cost_nanos" : "tokens";
  const show = measure === "cost" ? usd : whole;
  const totals = buckets.map((bucket) =>
    Object.values(bucket.features).reduce((sum, feature) => sum + feature[field], 0),
  );
  const peak = Math.max(0, ...totals);
  const top = niceCeiling(peak);
  const present = FEATURES.filter((feature) => buckets.some((bucket) => bucket.features[feature.id]));
  const active = hover != null ? buckets[hover] : null;
  const ends = [0, Math.floor((buckets.length - 1) / 2), buckets.length - 1];

  return (
    <Card
      title={`${measure} over time`}
      note={range === "today" ? "Each hour of today, Malaysian time." : "Each day, Malaysian time."}
      tick="var(--accent)"
      action={
        <Seg
          label="Measure"
          value={measure}
          onChange={setMeasure}
          options={[{ id: "tokens", label: "tokens" }, { id: "cost", label: "cost" }]}
        />
      }
    >
      <ul className="mb-3 flex min-h-4 flex-wrap gap-x-4 gap-y-1">
        {present.map((feature) => (
          <li key={feature.id} className="flex items-center gap-1.5 text-[12px]" style={{ color: "var(--muted)" }}>
            <Swatch feature={feature.id} />
            {feature.label}
          </li>
        ))}
      </ul>

      <div className="flex gap-2">
        <div className="data flex h-40 shrink-0 flex-col justify-between text-right text-[9px]" style={{ color: "var(--faint)" }} aria-hidden="true">
          {peak > 0 && [top, top / 2, 0].map((tick) => (
            <span key={tick} className="leading-none">{measure === "cost" ? usd(tick) : compact(tick)}</span>
          ))}
        </div>

        <div className="relative flex-1" onMouseLeave={() => setHover(null)}>
          {[0, 50, 100].map((at) => (
            <span key={at} className="absolute inset-x-0 h-px" style={{ top: `${at}%`, background: "var(--line)" }} aria-hidden="true" />
          ))}
          <div className="relative flex h-40 items-end">
            {buckets.map((bucket, index) => (
              <button
                key={bucket.key}
                type="button"
                className="flex h-full flex-1 flex-col-reverse items-center"
                style={{ background: hover === index ? "var(--surface-hover)" : "transparent" }}
                onMouseEnter={() => setHover(index)}
                onFocus={() => setHover(index)}
                onBlur={() => setHover(null)}
                aria-label={`${bucketLabel(bucket.key)}: ${show(totals[index])}${measure === "tokens" ? " tokens" : ""}`}
              >
                {FEATURES.filter((feature) => bucket.features[feature.id]?.[field] > 0).map((feature, position, stack) => (
                  <span
                    key={feature.id}
                    className="w-[72%] max-w-6 shrink-0"
                    style={{
                      height: `${(bucket.features[feature.id][field] / top) * 100}%`,
                      minHeight: 2,
                      background: feature.color,
                      backgroundClip: "content-box",
                      // The gap between stacked parts.
                      paddingTop: position < stack.length - 1 ? 2 : 0,
                      borderRadius: position === stack.length - 1 ? "3px 3px 0 0" : 0,
                    }}
                  />
                ))}
              </button>
            ))}
          </div>

          {active && (
            <div
              className="pointer-events-none absolute top-1 z-10 w-44 border p-2 text-[11px]"
              style={{
                // Beside the column, on whichever side has room.
                ...(hover < buckets.length / 2
                  ? { left: `calc(${((hover + 1) / buckets.length) * 100}% + 4px)` }
                  : { right: `calc(${(1 - hover / buckets.length) * 100}% + 4px)` }),
                background: "var(--surface-2)",
                borderColor: "var(--line-strong)",
              }}
            >
              <p className="flex justify-between gap-2">
                <span style={{ color: "var(--muted)" }}>{bucketLabel(active.key)}</span>
                <span className="data">{show(totals[hover])}</span>
              </p>
              {FEATURES.filter((feature) => active.features[feature.id]).map((feature) => (
                <p key={feature.id} className="mt-1 flex items-center gap-1.5">
                  <Swatch feature={feature.id} />
                  {feature.label}
                  <span className="data ml-auto">{show(active.features[feature.id][field])}</span>
                </p>
              ))}
            </div>
          )}

          {peak === 0 && (
            <p className="absolute inset-0 grid place-items-center text-[13px]" style={{ color: "var(--faint)" }}>
              No model calls in this period.
            </p>
          )}
        </div>
      </div>

      <div className="mt-2 flex justify-between pl-10">
        {ends.map((index) => (
          <span key={index} className="data text-[9px]" style={{ color: "var(--faint)" }}>
            {bucketLabel(buckets[index].key)}
          </span>
        ))}
      </div>

      {peak > 0 && (
        <details className="mt-3">
          <summary className="data cursor-pointer text-[11px]" style={{ color: "var(--muted)" }}>show as a table</summary>
          <Table
            head={["when", ...present.map((feature) => feature.label), "total"]}
            rows={buckets
              .map((bucket, index) => ({
                key: bucket.key,
                cells: [
                  bucketLabel(bucket.key),
                  ...present.map((feature) => show(bucket.features[feature.id]?.[field] ?? 0)),
                  show(totals[index]),
                ],
                empty: totals[index] === 0,
              }))
              .filter((row) => !row.empty)}
          />
        </details>
      )}
    </Card>
  );
}

/** First column is text, the rest are figures. Scrolls sideways on a phone. */
function Table({ head, rows, left = 1 }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="w-full border-collapse text-[12px]">
        <thead>
          <tr>
            {head.map((title, index) => (
              <th
                key={title}
                scope="col"
                className={`whitespace-nowrap py-1.5 pr-4 last:pr-0 ${index < left ? "text-left" : "text-right"}`}
                style={{ borderBottom: "1px solid var(--line-strong)" }}
              >
                <span className="label">{title}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={row.fresh ? "animate-rise" : undefined} title={row.title}>
              {row.cells.map((cell, index) => (
                <td
                  key={head[index]}
                  className={`whitespace-nowrap py-1.5 pr-4 last:pr-0 ${index < left ? "text-left" : "data text-right text-[11px]"}`}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Breakdown({ title, note, rows, labelOf, total }) {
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

function Calls({ calls, more, onMore, nameOf, range }) {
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

/* --- page ----------------------------------------------------------------- */

export default function UsagePage() {
  const [range, setRange] = useState("today");
  const [user, setUser] = useState("");
  const [feature, setFeature] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  // Announcements come in bursts (one call ends as the next starts). One
  // request at a time, and one more afterwards if anything changed meanwhile.
  const latest = useRef(0);
  const busy = useRef(false);
  const again = useRef(false);

  const load = useCallback(async () => {
    const ticket = ++latest.current;
    busy.current = true;
    try {
      const next = await getUsage({ range, user, feature, limit });
      if (ticket !== latest.current) return;
      setData(next);
      setError(null);
    } catch (failure) {
      if (ticket === latest.current) setError(failure.message);
    } finally {
      if (ticket === latest.current) {
        busy.current = false;
        if (again.current) {
          again.current = false;
          load();
        }
      }
    }
  }, [range, user, feature, limit]);

  const refresh = useCallback(() => {
    if (busy.current) again.current = true;
    else load();
  }, [load]);

  useEffect(() => {
    load();
    return () => {
      // Whatever this load brings back is for filters no longer shown.
      latest.current += 1;
      busy.current = false;
      again.current = false;
    };
  }, [load]);

  useLiveUpdates(["usage"], refresh);

  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const names = useMemo(
    () => Object.fromEntries((data?.users ?? []).map((account) => [account.id, account.name])),
    [data?.users],
  );
  const nameOf = (id) => (id ? names[id] ?? "deleted user" : "no user");

  const choose = (setter) => (value) => {
    setter(value);
    setLimit(PAGE);
  };

  const total = data ? tokensOf(data.totals) : 0;

  return (
    <main className="scroll-thin flex-1 overflow-y-auto">
      <div className="safe-bottom mx-auto max-w-6xl space-y-3 px-3 py-5 sm:px-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="label">owner only</p>
            <h1 className="display mt-1 text-[26px]">Token usage</h1>
          </div>
          <p className="data flex items-center gap-2 text-[11px]" style={{ color: error ? "var(--pace-over)" : "var(--muted)" }}>
            <span
              className="inline-block h-2 w-2 rounded-full"
              style={{ background: error ? "var(--pace-over)" : "var(--pace-good)" }}
              aria-hidden="true"
            />
            {error ? `not updating: ${error}` : data ? `live, updated ${clock(data.as_of)}` : "loading"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Seg label="Period" options={RANGES} value={range} onChange={choose(setRange)} />
          <div className="w-40">
            <select className="control control--sm" aria-label="User" value={user} onChange={(event) => choose(setUser)(event.target.value)}>
              <option value="">all users</option>
              {(data?.users ?? []).map((account) => (
                <option key={account.id} value={account.id}>{account.name}</option>
              ))}
            </select>
          </div>
          <div className="w-40">
            <select className="control control--sm" aria-label="Used for" value={feature} onChange={(event) => choose(setFeature)(event.target.value)}>
              <option value="">all uses</option>
              {FEATURES.map((option) => (
                <option key={option.id} value={option.id}>{option.label}</option>
              ))}
            </select>
          </div>
        </div>

        {data && (
          <>
            <Running running={data.running} nameOf={nameOf} />
            <Totals totals={data.totals} />
            <OverTime buckets={data.buckets} range={data.range} />
            <Breakdown
              title="by use"
              note="Share is of all tokens in the period."
              rows={data.by_feature}
              total={total}
              labelOf={(key) => (
                <span className="inline-flex items-center gap-1.5" title={FEATURE[key]?.about}>
                  <Swatch feature={key} />
                  {FEATURE[key]?.label ?? key}
                </span>
              )}
            />
            <Breakdown title="by user" rows={data.by_user} total={total} labelOf={nameOf} />
            <Breakdown title="by model" rows={data.by_model} total={total} labelOf={(key) => key} />
            <Calls
              // A different filter is a different list, not newly arrived calls.
              key={`${range}|${user}|${feature}`}
              calls={data.calls}
              more={data.more_calls && limit < MAX_CALLS}
              onMore={() => setLimit((value) => Math.min(MAX_CALLS, value + PAGE * 2))}
              nameOf={nameOf}
              range={data.range}
            />
            <p className="text-[12px]" style={{ color: "var(--faint)" }}>
              Cost is an estimate from Google&rsquo;s published paid prices per million tokens:{" "}
              {Object.entries(data.prices)
                .map(([model, price]) =>
                  price.output === 0
                    ? `${model} free`
                    : `${model} $${price.input} input, $${price.cached} cached, $${price.output} output`,
                )
                .join("; ")}
              . On the free tier the real cost is zero.
            </p>
          </>
        )}
      </div>
    </main>
  );
}
