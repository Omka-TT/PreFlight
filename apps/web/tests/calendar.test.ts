import { describe, expect, it } from "vitest";

import {
  addMonths,
  gridRange,
  isoDate,
  monthGrid,
  parseIsoDate,
  startOfWeek,
} from "@/lib/calendar";

describe("даты контент-плана", () => {
  it("строка даты без часовых поясов", () => {
    expect(isoDate(new Date(2026, 11, 1))).toBe("2026-12-01");
    expect(isoDate(parseIsoDate("2026-02-28"))).toBe("2026-02-28");
  });

  it("неделя с понедельника", () => {
    // 6 декабря 2026 — воскресенье.
    expect(isoDate(startOfWeek(new Date(2026, 11, 6)))).toBe("2026-11-30");
    expect(isoDate(startOfWeek(new Date(2026, 11, 7)))).toBe("2026-12-07");
  });

  it("сетка месяца — полные недели, период запроса не длиннее 62 дней", () => {
    const weeks = monthGrid(new Date(2026, 11, 15));
    expect(weeks.every((week) => week.length === 7)).toBe(true);
    expect(isoDate(weeks[0]![0]!)).toBe("2026-11-30");
    expect(isoDate(weeks[weeks.length - 1]![6]!)).toBe("2027-01-03");
    expect(gridRange(new Date(2026, 11, 1))).toEqual({ from: "2026-11-30", to: "2027-01-03" });
    expect(isoDate(addMonths(new Date(2026, 11, 31), 1))).toBe("2027-01-01");
  });
});
