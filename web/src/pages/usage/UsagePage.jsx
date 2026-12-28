import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import Seg from "../../components/Seg.jsx";
import { getUsage } from "../../lib/api.js";
import Breakdown from "./Breakdown.jsx";
import Calls from "./Calls.jsx";
import { FEATURE, FEATURES, Swatch } from "./features.jsx";
import { clock, tokensOf } from "./format.js";
import OverTime from "./OverTime.jsx";
import Running from "./Running.jsx";
import Totals from "./Totals.jsx";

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

export default function UsagePage() {
  const [range, setRange] = useState("today");
  const [user, setUser] = useState("");
  const [feature, setFeature] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const { data, error } = useQuery({
    queryKey: ["usage", range, user, feature, limit],
    queryFn: () => getUsage({ range, user, feature, limit }),
    placeholderData: keepPreviousData,
    refetchInterval: POLL_MS,
  });

  const names = Object.fromEntries((data?.users ?? []).map((account) => [account.id, account.name]));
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
            {error ? `not updating: ${error.message}` : data ? `live, updated ${clock(data.as_of)}` : "loading"}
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
