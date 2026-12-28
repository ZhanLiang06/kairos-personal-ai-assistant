import { expect, test } from "vitest";

import { bucketLabel, compact, niceCeiling, share, usd } from "./format.js";

test("small costs keep enough digits to differ", () => {
  expect([null, 0, 100, 1_234_000, 50_000_000, 2_500_000_000].map(usd)).toEqual([
    "—", "$0", "<$0.000001", "$0.001234", "$0.0500", "$2.50",
  ]);
});

test("large counts are shortened", () => {
  expect(compact(9_999)).toBe("9,999");
  // Some browsers and Node versions write the K in lower case.
  expect(compact(12_345)).toMatch(/^12\.3k$/i);
});

test("the axis ends on a round number at or above the peak", () => {
  expect([0, 1, 3, 41, 100, 730].map(niceCeiling)).toEqual([1, 1, 4, 50, 100, 1000]);
});

test("a share of nothing is zero", () => expect(share(1, 0)).toBe("0%"));

test("hours and days are labelled differently", () => {
  expect(bucketLabel("2026-12-28T09")).toBe("09:00");
  expect(bucketLabel("2026-12-28")).toBe("28 Dec");
});
