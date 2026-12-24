import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import {
  IST_LABEL, formatDayKey, istPresetRange, istToday, shiftDayKey,
  type DayKey, type DayPreset, type Instant,
} from "@/services/istTime";

/* Compact date-range filter: one select-shaped trigger opening a calendar
   popover. The popover is portalled to document.body and positioned fixed —
   the same pattern as MenuButton — so no table header, sticky bar or
   overflow-clipping card can hide it, and it repositions on scroll/resize.

   Values are India calendar days as `YYYY-MM-DD` keys ("" = unbounded).
   "Today", the presets and the month the calendar opens on come from India
   time (services/istTime), never from the device's own zone; the grid is
   plain day-key arithmetic, so it reads the same on every device. */

const DOW = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** `{ y, m (0–11), d }` of a day key, or null when it is not one. */
function partsOf(key: string): { y: number; m: number; d: number } | null {
  if (!formatDayKey(key, "")) return null;
  const [y, m, d] = key.split("-").map(Number);
  return { y, m: m - 1, d };
}
const firstOfMonth = (y: number, m: number): DayKey =>
  `${y}-${String(m + 1).padStart(2, "0")}-01`;
/** 0 = Sunday. A day key's weekday is the same in every zone. */
const weekdayOf = (key: DayKey) => {
  const p = partsOf(key)!;
  return new Date(Date.UTC(p.y, p.m, p.d)).getUTCDay();
};

/** `24-07-2026`, `20-07-2026 – 24-07-2026`, `From …`, `Until …`. */
export function rangeLabel(from: string, to: string, emptyLabel = "All dates"): string {
  const a = formatDayKey(from, "");
  const b = formatDayKey(to, "");
  if (!a && !b) return emptyLabel;
  if (a && b) return from === to ? a : `${a} – ${b}`;
  return a ? `From ${a}` : `Until ${b}`;
}

const PRESETS: { label: string; preset: DayPreset }[] = [
  { label: "Today", preset: "today" },
  { label: "Yesterday", preset: "yesterday" },
  { label: "Last 7 days", preset: "last7" },
  { label: "Last 30 days", preset: "last30" },
  { label: "This month", preset: "thisMonth" },
];

/** The preset buttons as India days, both ends included. */
export function presets(now: Instant = new Date()): { label: string; from: string; to: string }[] {
  return PRESETS.map(({ label, preset }) => ({ label, ...istPresetRange(preset, now) }));
}

/** The month a calendar opens on: the chosen range's, else India's current month. */
const seedMonth = (from: string, to: string) => {
  const seed = partsOf(from) ?? partsOf(to) ?? partsOf(istToday())!;
  return { y: seed.y, m: seed.m };
};

export function DateRangePicker({ from, to, max, onChange, label = "Filter by date range", emptyLabel }: {
  from: string;
  to: string;
  /** Latest selectable India day (`YYYY-MM-DD`), typically `istToday()`. */
  max?: string;
  onChange: (from: string, to: string) => void;
  label?: string;
  /** Trigger text while no dates are chosen. */
  emptyLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null);
  // First click of an in-progress range; committed via onChange on the second.
  const [pending, setPending] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [month, setMonth] = useState<{ y: number; m: number }>(() => seedMonth(from, to));
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popRef = useRef<HTMLDivElement>(null);

  const close = () => {
    setOpen(false);
    setPosition(null);
    setPending(null);
    setHovered(null);
  };
  const openAtCurrent = () => {
    setMonth(seedMonth(from, to));
    setOpen(true);
  };

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!triggerRef.current?.contains(t) && !popRef.current?.contains(t)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        close();
        triggerRef.current?.focus();
      }
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const anchor = triggerRef.current?.getBoundingClientRect();
      const pop = popRef.current;
      if (!anchor || !pop) return;
      const gap = 8;
      // offsetWidth/Height are transform-independent: measuring through
      // getBoundingClientRect during the pop-in scale animation reads the
      // popover a few px small and leaves it clamped against the viewport edge.
      const width = pop.offsetWidth || 380;
      const height = pop.offsetHeight || 320;
      // Right-aligned to the trigger (it sits at the toolbar's right end),
      // clamped fully inside the viewport on every side.
      const left = Math.max(gap, Math.min(
        Math.max(anchor.right - width, anchor.left),
        window.innerWidth - width - gap,
      ));
      const below = anchor.bottom + 4;
      const openUpward = height > window.innerHeight - below - gap && anchor.top - gap > window.innerHeight - below;
      const top = Math.max(gap, Math.min(
        openUpward ? anchor.top - height - 4 : below,
        window.innerHeight - height - gap,
      ));
      setPosition({ top, left });
    };
    place();
    // Re-measure once the popover has painted at its settled size — the first
    // pass can read a not-yet-final width and leave it a few px off-screen.
    const raf = requestAnimationFrame(place);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, month]);

  const apply = (a: string, b: string) => {
    onChange(a, b);
    close();
  };
  const pickDay = (key: string) => {
    if (!pending) {
      setPending(key);
      return;
    }
    // Second click completes the range; picking the earlier day second just
    // swaps the ends, so an inverted range cannot be produced.
    apply(pending <= key ? pending : key, pending <= key ? key : pending);
  };

  /* 6 fixed weeks so the popover never changes height while browsing. */
  const first = firstOfMonth(month.y, month.m);
  const start = shiftDayKey(first, -weekdayOf(first));
  const cells = Array.from({ length: 42 }, (_, i) => shiftDayKey(start, i));
  const monthTitle = `${MONTH_NAMES[month.m]} ${month.y}`;
  const nextMonth = month.m === 11 ? firstOfMonth(month.y + 1, 0) : firstOfMonth(month.y, month.m + 1);
  const nextDisabled = max ? nextMonth > max : false;

  // While picking, preview the span between the first click and the hovered
  // day; otherwise show the committed range.
  const [lo, hi] = pending
    ? [pending, hovered ?? pending].sort()
    : [from || to, to || from];
  const active = Boolean(lo && hi);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`drp-trigger${from || to ? " has-value" : ""}`}
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => (open ? close() : openAtCurrent())}
      >
        <Icon name="calendar" size={14} />
        <span className="drp-trigger-value">{rangeLabel(from, to, emptyLabel)}</span>
        <Icon name="chevron-down" size={13} />
      </button>
      {open && createPortal(
        <div
          ref={popRef}
          className="drp-pop"
          role="dialog"
          aria-label="Choose date range"
          style={{
            position: "fixed",
            top: position?.top ?? 0,
            left: position?.left ?? 0,
            visibility: position ? "visible" : "hidden",
            zIndex: 100,
          }}
        >
          <div className="drp-presets">
            {presets().map((p) => (
              <button key={p.label} type="button" className="drp-preset" onClick={() => apply(p.from, p.to)}>
                {p.label}
              </button>
            ))}
          </div>
          <div className="drp-cal">
            <div className="drp-head">
              <button type="button" className="drp-nav" aria-label="Previous month"
                      onClick={() => setMonth(({ y, m }) => ({ y: m ? y : y - 1, m: m ? m - 1 : 11 }))}>
                <Icon name="chevron-left" size={14} />
              </button>
              <span className="drp-month">{monthTitle}</span>
              <button type="button" className="drp-nav" aria-label="Next month" disabled={nextDisabled}
                      onClick={() => setMonth(({ y, m }) => ({ y: m === 11 ? y + 1 : y, m: m === 11 ? 0 : m + 1 }))}>
                <Icon name="chevron-right" size={14} />
              </button>
            </div>
            <div className="drp-grid" onMouseLeave={() => setHovered(null)}>
              {DOW.map((d) => <span key={d} className="drp-dow" aria-hidden="true">{d}</span>)}
              {cells.map((key) => {
                const day = partsOf(key)!;
                const disabled = Boolean(max && key > max);
                const inRange = active && key >= lo && key <= hi;
                const isEdge = key === lo || key === hi || key === pending;
                return (
                  <button
                    key={key}
                    type="button"
                    className={`drp-day${day.m !== month.m ? " outside" : ""}${inRange ? " in-range" : ""}${isEdge ? " edge" : ""}`}
                    disabled={disabled}
                    aria-label={`${day.d} ${MONTH_NAMES[day.m]} ${day.y}`}
                    aria-pressed={isEdge}
                    onClick={() => pickDay(key)}
                    onMouseEnter={() => setHovered(key)}
                  >
                    {day.d}
                  </button>
                );
              })}
            </div>
            <div className="drp-foot">
              <span>{pending ? "Now pick the end day" : "Pick a start day"} · India days ({IST_LABEL})</span>
              {(from || to || pending) && (
                <button type="button" className="drp-clear" onClick={() => apply("", "")}>
                  Clear dates
                </button>
              )}
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
