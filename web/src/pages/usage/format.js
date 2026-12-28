export const whole = (value) => Math.round(value).toLocaleString("en-GB");

export function compact(value) {
  if (value < 10_000) return whole(value);
  return new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

/** Calls cost fractions of a cent, so small amounts keep enough digits to differ. */
export function usd(nanos) {
  if (nanos == null) return "—";
  const dollars = nanos / 1e9;
  if (dollars === 0) return "$0";
  if (dollars < 0.000001) return "<$0.000001";
  if (dollars < 0.01) return `$${dollars.toFixed(6)}`;
  return `$${dollars.toFixed(dollars < 1 ? 4 : 2)}`;
}

export const seconds = (ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);
export const share = (part, total) => (total > 0 ? `${Math.round((part / total) * 100)}%` : "0%");
export const tokensOf = (row) => row.input_tokens + row.output_tokens;

// Every time on this page is Malaysian, matching the server's day boundaries.
const ZONE = "Asia/Kuala_Lumpur";
export const clock = (iso) => new Date(iso).toLocaleTimeString("en-GB", { timeZone: ZONE });
export const day = (iso) => new Date(iso).toLocaleDateString("en-GB", { timeZone: ZONE, day: "2-digit", month: "short" });

export function bucketLabel(key) {
  if (key.includes("T")) return `${key.slice(11, 13)}:00`;
  return day(`${key}T12:00:00+08:00`);
}

/** The next round number up, so the axis ends somewhere readable. */
export function niceCeiling(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 4, 5, 10].map((step) => step * power).find((step) => step >= value * 0.9999);
}
