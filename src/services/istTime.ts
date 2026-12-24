/* The one place the product turns an instant into text, and a calendar day
   into instants.

   Every date and time a person sees is India time (Asia/Kolkata, UTC+05:30),
   whatever the browser's or the operating system's own zone is:

     24-12-2026 07:30:45 AM IST      formatIstDateTime
     24-12-2026                      formatIstDate
     07:30:45 AM IST                 formatIstTime

   and "today", "yesterday", "this month" and every date filter mean India
   calendar days: 24 Dec 2026 is 2026-12-23T18:30:00Z up to, not including,
   2026-12-24T18:30:00Z.

   Nothing here reads the device's zone. Instants are taken from the API as
   ISO-8601 with an offset ("Z" or "+05:30"); a value without an offset is
   read as UTC, the way the API has always meant it. Durations, epoch values
   and elapsed clocks are not dates and do not belong here. */

export const IST_TIME_ZONE = "Asia/Kolkata";
export const IST_LABEL = "IST";
/** India time has no daylight saving: the offset is constant. */
export const IST_OFFSET_MINUTES = 330;
const IST_OFFSET_MS = IST_OFFSET_MINUTES * 60_000;
const DAY_MS = 86_400_000;

/** What is shown where there is no instant to show. */
export const NO_TIME = "—";

export type Instant = string | number | Date | null | undefined;

const pad2 = (n: number) => String(n).padStart(2, "0");

const HAS_ZONE = /(?:[zZ]|[+-]\d{2}:?\d{2})$/;
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
/** The start of every ISO-8601 date-time, with or without an offset. */
const NAIVE_DATE_TIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/;

/** The instant a value names, or null when it names none ("", "—", junk).
    A date-time without an offset is UTC; a bare `YYYY-MM-DD` is the start of
    that India day (it is a calendar day, not an instant). */
export function toInstant(value: Instant): Date | null {
  if (value === null || value === undefined) return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    // Epoch seconds and epoch milliseconds both reach the UI.
    const at = new Date(Math.abs(value) < 1e11 ? value * 1000 : value);
    return Number.isNaN(at.getTime()) ? null : at;
  }
  const text = value.trim();
  if (!text || text === NO_TIME) return null;
  if (DATE_ONLY.test(text)) return istDayStart(text);
  // "…+00:00Z" was written by two endpoints before 2026-12-24: one offset is enough.
  const cleaned = text.replace(/([+-]\d{2}:?\d{2})[zZ]$/, "$1");
  const spaced = cleaned.replace(" ", "T");
  // Only ISO-8601 is an instant. Anything else ("24-12-2026", "Dec 24, 2026",
  // text already formatted for people) is left to JavaScript's legacy parser
  // by `new Date`, which guesses month-first and reads it in the device's
  // zone: such text names no instant here.
  if (!NAIVE_DATE_TIME.test(spaced)) return null;
  const at = new Date(NAIVE_DATE_TIME.test(spaced) && !HAS_ZONE.test(spaced) ? `${spaced}Z` : spaced);
  return Number.isNaN(at.getTime()) ? null : at;
}

export interface IstParts {
  year: number;
  /** 1–12 */
  month: number;
  day: number;
  /** 0–23 */
  hour: number;
  minute: number;
  second: number;
  millisecond: number;
  /** 0 = Sunday */
  weekday: number;
}

/** The India wall-clock fields of an instant. */
export function istParts(value: Instant): IstParts | null {
  const at = toInstant(value);
  if (!at) return null;
  // Shifting the instant and reading UTC fields gives India's wall clock on
  // every device: no device zone, no locale data, no daylight saving.
  const shifted = new Date(at.getTime() + IST_OFFSET_MS);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
    second: shifted.getUTCSeconds(),
    millisecond: shifted.getUTCMilliseconds(),
    weekday: shifted.getUTCDay(),
  };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export interface IstFormatOptions {
  /** Leave the seconds out where room is tight ("07:30 AM"). Default: shown. */
  seconds?: boolean;
  /** Leave the " IST" label out where a heading already says it. Default: shown. */
  zone?: boolean;
  /** Shown when the value names no instant. Default: "—". */
  empty?: string;
}

function clock(p: IstParts, seconds: boolean): string {
  const hour12 = p.hour % 12 === 0 ? 12 : p.hour % 12;
  return `${pad2(hour12)}:${pad2(p.minute)}${seconds ? `:${pad2(p.second)}` : ""} ${p.hour < 12 ? "AM" : "PM"}`;
}

const dmy = (p: Pick<IstParts, "year" | "month" | "day">) => `${pad2(p.day)}-${pad2(p.month)}-${p.year}`;

/** `24-12-2026 07:30:45 AM IST` */
export function formatIstDateTime(value: Instant, options: IstFormatOptions = {}): string {
  const p = istParts(value);
  if (!p) return options.empty ?? NO_TIME;
  return `${dmy(p)} ${clock(p, options.seconds !== false)}${options.zone === false ? "" : ` ${IST_LABEL}`}`;
}

/** `24-12-2026` — the India calendar day the instant falls on. */
export function formatIstDate(value: Instant, options: Pick<IstFormatOptions, "empty"> = {}): string {
  const p = istParts(value);
  return p ? dmy(p) : options.empty ?? NO_TIME;
}

/** `07:30:45 AM IST` */
export function formatIstTime(value: Instant, options: IstFormatOptions = {}): string {
  const p = istParts(value);
  if (!p) return options.empty ?? NO_TIME;
  return `${clock(p, options.seconds !== false)}${options.zone === false ? "" : ` ${IST_LABEL}`}`;
}

/** `24 Dec` / `24 Dec 2026` — for chart axes and other places with no room
    for a full date. Still the India day. */
export function formatIstDayShort(value: Instant, options: { year?: boolean; weekday?: boolean; empty?: string } = {}): string {
  const p = istParts(value);
  if (!p) return options.empty ?? NO_TIME;
  return `${options.weekday ? `${WEEKDAYS[p.weekday]}, ` : ""}${p.day} ${MONTHS[p.month - 1]}${options.year ? ` ${p.year}` : ""}`;
}

/* ---------- calendar days ---------- */

/** A calendar day as `YYYY-MM-DD`: what date pickers hold and the API reads. */
export type DayKey = string;

const keyFrom = (year: number, month: number, day: number): DayKey => `${year}-${pad2(month)}-${pad2(day)}`;

function splitKey(key: DayKey): [number, number, number] | null {
  if (!DATE_ONLY.test(key ?? "")) return null;
  const [y, m, d] = key.split("-").map(Number);
  const check = new Date(Date.UTC(y, m - 1, d));
  return check.getUTCFullYear() === y && check.getUTCMonth() === m - 1 && check.getUTCDate() === d ? [y, m, d] : null;
}

/** The India calendar day an instant falls on (default: now). */
export function istDayKey(value: Instant = new Date()): DayKey {
  const p = istParts(value);
  return p ? keyFrom(p.year, p.month, p.day) : "";
}

/** Today in India, whatever the device's date is. */
export const istToday = (now: Instant = new Date()): DayKey => istDayKey(now);

/** A day key moved by whole days (negative = earlier). */
export function shiftDayKey(key: DayKey, days: number): DayKey {
  const parts = splitKey(key);
  if (!parts) return "";
  const moved = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]) + days * DAY_MS);
  return keyFrom(moved.getUTCFullYear(), moved.getUTCMonth() + 1, moved.getUTCDate());
}

/** `24-12-2026` for a day key; "" stays the empty label. */
export function formatDayKey(key: DayKey, empty = NO_TIME): string {
  const parts = splitKey(key);
  return parts ? `${pad2(parts[2])}-${pad2(parts[1])}-${parts[0]}` : empty;
}

/** The first instant of an India day. */
export function istDayStart(key: DayKey): Date | null {
  const parts = splitKey(key);
  return parts ? new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]) - IST_OFFSET_MS) : null;
}

/** The first instant of the NEXT India day: the exclusive end of this one. */
export function istDayEnd(key: DayKey): Date | null {
  const start = istDayStart(key);
  return start ? new Date(start.getTime() + DAY_MS) : null;
}

/** `[from, before)` as ISO instants for India days `first`..`last`, both
    days included. Either end may be "" (open). */
export function istDayRange(first: DayKey, last: DayKey): { from?: string; before?: string } {
  return {
    from: istDayStart(first)?.toISOString(),
    before: istDayEnd(last)?.toISOString(),
  };
}

export type DayPreset = "today" | "yesterday" | "last7" | "last30" | "thisWeek" | "thisMonth";

/** Named ranges as India days, both ends included. The week starts on Monday. */
export function istPresetRange(preset: DayPreset, now: Instant = new Date()): { from: DayKey; to: DayKey } {
  const today = istToday(now);
  const p = istParts(now)!;
  switch (preset) {
    case "today": return { from: today, to: today };
    case "yesterday": return { from: shiftDayKey(today, -1), to: shiftDayKey(today, -1) };
    case "last7": return { from: shiftDayKey(today, -6), to: today };
    case "last30": return { from: shiftDayKey(today, -29), to: today };
    case "thisWeek": return { from: shiftDayKey(today, -((p.weekday + 6) % 7)), to: today };
    case "thisMonth": return { from: keyFrom(p.year, p.month, 1), to: today };
  }
}

/* ---------- date and time a person types ---------- */

/** The value of an `<input type="datetime-local">` (`YYYY-MM-DDTHH:mm`), read
    as India time, as the ISO instant to send to the API. */
export function istInputToIso(local: string): string | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(local ?? "");
  if (!match) return undefined;
  const [, y, mo, d, h, mi, s] = match;
  const at = new Date(Date.UTC(+y, +mo - 1, +d, +h, +mi, +(s ?? 0)) - IST_OFFSET_MS);
  return Number.isNaN(at.getTime()) ? undefined : at.toISOString();
}

/** An instant as the India-time value of an `<input type="datetime-local">`. */
export function isoToIstInput(value: Instant): string {
  const p = istParts(value);
  return p ? `${keyFrom(p.year, p.month, p.day)}T${pad2(p.hour)}:${pad2(p.minute)}` : "";
}
