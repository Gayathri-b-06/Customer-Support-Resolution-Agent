import { describe, expect, it } from "vitest";
import { formatKolkataCalendarDate } from "./dateTextUtils";

describe("formatKolkataCalendarDate", () => {
  it("keeps a midnight UTC timestamp on the Kolkata calendar date", () => {
    expect(formatKolkataCalendarDate("2025-01-01T00:00:00Z")).toBe("Jan 1, 2025");
  });

  it("converts a late-evening UTC timestamp to the next Kolkata date", () => {
    expect(formatKolkataCalendarDate("2025-01-01T20:00:00Z")).toBe("Jan 2, 2025");
  });
});
