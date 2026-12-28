import { useState } from "react";

import Card from "../../components/Card.jsx";
import Seg from "../../components/Seg.jsx";
import { FEATURES, Swatch } from "./features.jsx";
import { bucketLabel, compact, niceCeiling, usd, whole } from "./format.js";
import Table from "./Table.jsx";

export default function OverTime({ buckets, range }) {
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
