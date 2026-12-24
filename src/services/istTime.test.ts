import { afterEach, describe, expect, it, vi } from "vitest";
import {
  formatDayKey, formatIstDate, formatIstDateTime, formatIstDayShort, formatIstTime, isoToIstInput,
  istDayEnd, istDayKey, istDayRange, istDayStart, istInputToIso, istParts, istPresetRange, istToday,
  shiftDayKey, toInstant,
} from "./istTime";

/* These run in whatever zone the machine has; `pnpm test:zones` repeats the
   whole file under TZ=UTC, Asia/Kolkata, America/New_York and Asia/Dubai.
   The loop below additionally proves the results do not move when the
   device zone does, inside one process. */
const ZONES = ["UTC", "Asia/Kolkata", "America/New_York", "Asia/Dubai", "Pacific/Auckland"];

/* Node's own environment (assigning TZ moves the process's zone). The project
   has no Node type definitions, so it is reached through globalThis. */
const env = (globalThis as unknown as { process: { env: Record<string, string | undefined> } }).process.env;

afterEach(() => { vi.unstubAllEnvs(); vi.useRealTimers(); });

describe.each(ZONES)("with the device in %s", (zone) => {
  const inZone = <T,>(run: () => T): T => {
    const before = env.TZ;
    env.TZ = zone;
    try { return run(); } finally { if (before === undefined) delete env.TZ; else env.TZ = before; }
  };

  it("shows an instant as India date and time", () => inZone(() => {
    expect(formatIstDateTime("2026-12-24T02:00:45Z")).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDateTime("2026-12-24T07:30:45+05:30")).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDate("2026-12-24T02:00:45Z")).toBe("24-12-2026");
    expect(formatIstTime("2026-12-24T02:00:45Z")).toBe("07:30:45 AM IST");
    expect(formatIstDateTime("2026-12-24T02:00:45Z", { seconds: false, zone: false })).toBe("24-12-2026 07:30 AM");
  }));

  it("puts a late-evening UTC instant on the next India day", () => inZone(() => {
    expect(formatIstDateTime("2026-12-23T18:30:00Z")).toBe("24-12-2026 12:00:00 AM IST");
    expect(formatIstDateTime("2026-12-23T18:29:59Z")).toBe("23-12-2026 11:59:59 PM IST");
    expect(formatIstDateTime("2026-12-31T20:00:00Z")).toBe("01-01-2027 01:30:00 AM IST");
    expect(istDayKey("2026-12-23T18:30:00Z")).toBe("2026-12-24");
    expect(istDayKey("2026-12-23T18:29:59.999Z")).toBe("2026-12-23");
  }));

  it("reads noon and midnight on the twelve-hour clock", () => inZone(() => {
    expect(formatIstTime("2026-12-24T06:30:00Z")).toBe("12:00:00 PM IST");
    expect(formatIstTime("2026-12-24T07:30:00Z")).toBe("01:00:00 PM IST");
    expect(formatIstTime("2026-12-23T18:30:00Z")).toBe("12:00:00 AM IST");
  }));

  it("bounds an India day with an exclusive end", () => inZone(() => {
    expect(istDayStart("2026-12-24")!.toISOString()).toBe("2026-12-23T18:30:00.000Z");
    expect(istDayEnd("2026-12-24")!.toISOString()).toBe("2026-12-24T18:30:00.000Z");
    expect(istDayRange("2026-12-01", "2026-12-24")).toEqual({
      from: "2026-11-30T18:30:00.000Z", before: "2026-12-24T18:30:00.000Z",
    });
    expect(istDayRange("", "2026-12-24")).toEqual({ from: undefined, before: "2026-12-24T18:30:00.000Z" });
  }));

  it("takes today from India, not from the device", () => inZone(() => {
    // 23 Dec 19:00 UTC: still the 23rd in New York and UTC, already the 24th in India.
    const now = new Date("2026-12-23T19:00:00Z");
    expect(istToday(now)).toBe("2026-12-24");
    expect(istPresetRange("today", now)).toEqual({ from: "2026-12-24", to: "2026-12-24" });
    expect(istPresetRange("yesterday", now)).toEqual({ from: "2026-12-23", to: "2026-12-23" });
    expect(istPresetRange("last7", now)).toEqual({ from: "2026-12-18", to: "2026-12-24" });
    expect(istPresetRange("last30", now)).toEqual({ from: "2026-11-25", to: "2026-12-24" });
    expect(istPresetRange("thisWeek", now)).toEqual({ from: "2026-12-21", to: "2026-12-24" });   // Monday
    expect(istPresetRange("thisMonth", now)).toEqual({ from: "2026-12-01", to: "2026-12-24" });
  }));

  it("reads a typed date and time as India time", () => inZone(() => {
    expect(istInputToIso("2026-12-24T07:30")).toBe("2026-12-24T02:00:00.000Z");
    expect(istInputToIso("2026-12-24T00:15")).toBe("2026-12-23T18:45:00.000Z");
    expect(isoToIstInput("2026-12-24T02:00:00Z")).toBe("2026-12-24T07:30");
    expect(isoToIstInput(istInputToIso("2027-01-01T00:00"))).toBe("2027-01-01T00:00");
  }));
});

describe("what counts as an instant", () => {
  it("reads a date-time without an offset as UTC, never as device time", () => {
    expect(formatIstDateTime("2026-12-24T02:00:45")).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDateTime("2026-12-24 02:00:45")).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDateTime("2026-12-24T02:00:45.123456")).toBe("24-12-2026 07:30:45 AM IST");
  });

  it("reads the doubled offset two endpoints used to send", () => {
    expect(formatIstDateTime("2026-12-24T02:00:45.123456+00:00Z")).toBe("24-12-2026 07:30:45 AM IST");
  });

  it("reads epoch seconds, epoch milliseconds and Date objects", () => {
    const at = Date.UTC(2026, 11, 24, 2, 0, 45);
    expect(formatIstDateTime(at)).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDateTime(at / 1000)).toBe("24-12-2026 07:30:45 AM IST");
    expect(formatIstDateTime(new Date(at))).toBe("24-12-2026 07:30:45 AM IST");
  });

  it("does not guess at text that is not ISO-8601 (the legacy parser reads it month-first, in the device zone)", () => {
    // Already formatted for people, e.g. a day the API sends as text.
    expect(toInstant("10-12-2026")).toBeNull();
    expect(toInstant("20-10-2026")).toBeNull();
    expect(toInstant("Dec 24, 2026")).toBeNull();
    expect(toInstant("24 Dec 2026 07:30 AM")).toBeNull();
    expect(toInstant("12/10/2026")).toBeNull();
    expect(formatIstDate("10-12-2026")).toBe("—");
    expect(formatIstDate("10-12-2026", { empty: "10-12-2026" })).toBe("10-12-2026");
    expect(formatDayKey("10-12-2026", "10-12-2026")).toBe("10-12-2026");
  });

  it("reads a bare day as that India day", () => {
    expect(formatIstDate("2026-12-24")).toBe("24-12-2026");
    expect(formatDayKey("2026-12-24")).toBe("24-12-2026");
    expect(toInstant("2026-12-24")!.toISOString()).toBe("2026-12-23T18:30:00.000Z");
  });

  it.each([null, undefined, "", "   ", "—", "not a date", Number.NaN, new Date("x"), "2026-13-45T00:00:00Z"])(
    "shows a dash for %s", (value) => {
      expect(formatIstDateTime(value as never)).toBe("—");
      expect(formatIstDate(value as never)).toBe("—");
      expect(formatIstTime(value as never)).toBe("—");
      expect(istParts(value as never)).toBeNull();
    });

  it("uses the empty label it is given", () => {
    expect(formatIstDateTime("", { empty: "Never" })).toBe("Never");
    expect(formatDayKey("", "All dates")).toBe("All dates");
  });
});

describe("day arithmetic", () => {
  it("moves across months, years and leap days", () => {
    expect(shiftDayKey("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftDayKey("2027-01-01", -1)).toBe("2026-12-31");
    expect(shiftDayKey("2028-02-28", 1)).toBe("2028-02-29");
    expect(shiftDayKey("2026-03-01", -1)).toBe("2026-02-28");
    expect(shiftDayKey("2026-02-30", 1)).toBe("");              // not a day
  });

  it("names short days for charts", () => {
    expect(formatIstDayShort("2026-12-23T18:30:00Z")).toBe("24 Dec");
    expect(formatIstDayShort("2026-12-24", { year: true, weekday: true })).toBe("Thu, 24 Dec 2026");
  });

  it("reads the clock when asked for today", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-31T18:45:00Z"));
    expect(istToday()).toBe("2027-01-01");
    expect(istPresetRange("thisMonth")).toEqual({ from: "2027-01-01", to: "2027-01-01" });
  });
});
