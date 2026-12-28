import { expect, test } from "vitest";

import { daysInMonth, display, displayMinor, monthKey, ratio, shiftMonth, timeOfDay } from "./format.js";

test("money is shown with its currency, or a dash when there is none", () => {
  expect(display({ currency: "MYR", display: "1,284.50" })).toBe("MYR 1,284.50");
  expect(display(null)).toBe("—");
  expect(displayMinor(128450)).toBe("MYR 1,284.50");
});

test("a share of nothing is zero", () => {
  expect(ratio(5, 0)).toBe(0);
  expect(ratio(1, 4)).toBe(0.25);
});

test("months step over the end of a year", () => {
  expect(monthKey(new Date(2026, 0, 31))).toBe("2026-01");
  expect(shiftMonth("2026-01", -1)).toBe("2025-12");
  expect(shiftMonth("2026-12", 1)).toBe("2027-01");
});

test("February follows the leap year", () => {
  expect(daysInMonth("2026-02")).toBe(28);
  expect(daysInMonth("2028-02")).toBe(29);
});

test("midnight means no time was given", () => {
  expect(timeOfDay("2026-08-15T00:00:00")).toBe("—");
  expect(timeOfDay("2026-08-15T21:02:11")).toBe("21:02");
});
