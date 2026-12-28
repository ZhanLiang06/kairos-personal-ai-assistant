import { useState } from "react";

import Card from "../../components/Card.jsx";
import { dayNumber, display, displayMinor, minor, monthKey, monthLabel, ratio, shortDate } from "../../lib/format.js";

export default function DailyChart({ summary, month }) {
  const [hover, setHover] = useState(null);
  const days = summary.daily_totals;
  const peak = Math.max(1, ...days.map((day) => minor(day.expense)));
  const todayIndex = monthKey() === month ? new Date().getDate() - 1 : -1;

  const active = hover != null ? days[hover] : null;

  return (
    <Card
      title="daily spend"
      note="Every day of the month, including the quiet ones."
      action={
        <span className="data text-[12px]" style={{ color: active ? "var(--text)" : "var(--faint)" }}>
          {active ? `${shortDate(active.day)} · ${display(active.expense)}` : `peak ${displayMinor(peak, summary.base_currency)}`}
        </span>
      }
      tick="var(--accent)"
    >
      <div
        className="flex h-32 items-end gap-[2px]"
        onMouseLeave={() => setHover(null)}
        role="img"
        aria-label={`Daily spending for ${monthLabel(month)}`}
      >
        {days.map((day, index) => {
          const height = ratio(minor(day.expense), peak);
          const isToday = index === todayIndex;
          return (
            <button
              key={day.day}
              type="button"
              onMouseEnter={() => setHover(index)}
              onFocus={() => setHover(index)}
              className="group relative flex h-full flex-1 items-end"
              aria-label={`${shortDate(day.day)}: ${display(day.expense)}`}
            >
              <span
                className="w-full"
                style={{
                  height: `${Math.max(height * 100, minor(day.expense) > 0 ? 2 : 0)}%`,
                  background:
                    hover === index
                      ? "var(--accent)"
                      : isToday
                        ? "var(--pace-fast)"
                        : "var(--line-strong)",
                  transition: "background 120ms var(--ease)",
                }}
              />
            </button>
          );
        })}
      </div>

      <div className="mt-1.5 flex justify-between">
        {[0, Math.floor(days.length / 2), days.length - 1].map((index) => (
          <span key={index} className="data text-[9px]" style={{ color: "var(--faint)" }}>
            {days[index] ? dayNumber(days[index].day) : ""}
          </span>
        ))}
      </div>
    </Card>
  );
}
