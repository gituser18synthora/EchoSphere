import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DateRangePicker, presets, rangeLabel } from "@/components/DateRangePicker";

/* The picker works in India calendar days whatever zone the device is in.
   `pnpm test:zones` runs this file under TZ=UTC, Asia/Kolkata,
   America/New_York and Asia/Dubai; every expectation is a fixed day. */

// 19:00 UTC on 23 Dec 2026: the 23rd in UTC and New York, 00:30 on the 24th in India.
const NOW = "2026-12-23T19:00:00Z";

afterEach(() => { vi.useRealTimers(); });

const freeze = (instant: string) => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(instant));
};

describe("DateRangePicker presets are India days", () => {
  it("names today, yesterday, the last 7 and 30 days and this month from India's date at 2026-12-23T19:00:00Z", () => {
    expect(presets(NOW)).toEqual([
      { label: "Today", from: "2026-12-24", to: "2026-12-24" },
      { label: "Yesterday", from: "2026-12-23", to: "2026-12-23" },
      { label: "Last 7 days", from: "2026-12-18", to: "2026-12-24" },
      { label: "Last 30 days", from: "2026-11-25", to: "2026-12-24" },
      { label: "This month", from: "2026-12-01", to: "2026-12-24" },
    ]);
  });

  it("rolls the month and the year over with India's clock, not the device's", () => {
    // 18:45 UTC on 31 Dec is 00:15 on 1 Jan in India.
    const first = presets("2026-12-31T18:45:00Z");
    expect(first[0]).toEqual({ label: "Today", from: "2027-01-01", to: "2027-01-01" });
    expect(first[1]).toEqual({ label: "Yesterday", from: "2026-12-31", to: "2026-12-31" });
    expect(first[4]).toEqual({ label: "This month", from: "2027-01-01", to: "2027-01-01" });
    // One minute before India's midnight it is still the old year there.
    expect(presets("2026-12-31T18:29:00Z")[4]).toEqual({ label: "This month", from: "2026-12-01", to: "2026-12-31" });
  });

  it("reads the clock when no instant is given", () => {
    freeze(NOW);
    expect(presets()[0]).toEqual({ label: "Today", from: "2026-12-24", to: "2026-12-24" });
  });
});

describe("rangeLabel shows days as DD-MM-YYYY", () => {
  it("formats a range, a single day and open ends", () => {
    expect(rangeLabel("2026-07-20", "2026-07-24")).toBe("20-07-2026 – 24-07-2026");
    expect(rangeLabel("2026-12-30", "2027-01-02")).toBe("30-12-2026 – 02-01-2027");
    expect(rangeLabel("2026-07-24", "2026-07-24")).toBe("24-07-2026");
    expect(rangeLabel("2026-07-20", "")).toBe("From 20-07-2026");
    expect(rangeLabel("", "2026-07-24")).toBe("Until 24-07-2026");
    expect(rangeLabel("", "")).toBe("All dates");
    expect(rangeLabel("", "", "Custom dates")).toBe("Custom dates");
  });
});

describe("DateRangePicker calendar", () => {
  const open = (props: Partial<Parameters<typeof DateRangePicker>[0]> = {}) => {
    const onChange = vi.fn();
    render(<DateRangePicker from="" to="" onChange={onChange} {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Filter by date range" }));
    return { onChange, dialog: screen.getByRole("dialog", { name: "Choose date range" }) };
  };

  it("opens on India's current month and applies India's days from the preset buttons", () => {
    freeze(NOW);
    const { onChange, dialog } = open();
    expect(within(dialog).getByText("December 2026")).toBeInTheDocument();
    expect(within(dialog).getByText(/India days \(IST\)/)).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Today" }));
    expect(onChange).toHaveBeenLastCalledWith("2026-12-24", "2026-12-24");

    fireEvent.click(screen.getByRole("button", { name: "Filter by date range" }));
    fireEvent.click(screen.getByRole("button", { name: "This month" }));
    expect(onChange).toHaveBeenLastCalledWith("2026-12-01", "2026-12-24");
  });

  it("opens on India's new month when the device is still in the old one", () => {
    freeze("2026-12-31T18:45:00Z");
    const { dialog } = open();
    expect(within(dialog).getByText("January 2027")).toBeInTheDocument();
  });

  it("lays the month out on the right weekdays: December 2026 starts on a Tuesday", () => {
    freeze(NOW);
    const { dialog } = open();
    const days = [...dialog.querySelectorAll<HTMLButtonElement>(".drp-day")];
    expect(days).toHaveLength(42);
    // Six weeks from the Sunday on or before the 1st.
    expect(days[0]).toHaveAccessibleName("29 November 2026");
    expect(days[0]).toHaveClass("outside");
    expect(days[2]).toHaveAccessibleName("1 December 2026");
    expect(days[2]).not.toHaveClass("outside");
    expect(days[2]).toHaveTextContent("1");
    expect(days[41]).toHaveAccessibleName("9 January 2027");
    // No day appears twice (a device-zone daylight-saving step would repeat one).
    expect(new Set(days.map((d) => d.getAttribute("aria-label"))).size).toBe(42);
  });

  it("blocks days and months after the given India day", () => {
    freeze(NOW);
    const { dialog } = open({ max: "2026-12-24" });
    expect(within(dialog).getByRole("button", { name: "24 December 2026" })).toBeEnabled();
    expect(within(dialog).getByRole("button", { name: "25 December 2026" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Next month" })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Previous month" }));
    expect(within(dialog).getByText("November 2026")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Next month" })).toBeEnabled();
  });

  it("emits the picked days as keys, earlier day first, and echoes them as DD-MM-YYYY", () => {
    const { onChange, dialog } = open({ from: "2026-07-20", to: "2026-07-24" });
    // Opens on the chosen range's month, not on today's.
    expect(within(dialog).getByText("July 2026")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Filter by date range" })).toHaveTextContent("20-07-2026 – 24-07-2026");

    fireEvent.click(within(dialog).getByRole("button", { name: "24 July 2026" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "2 July 2026" }));
    expect(onChange).toHaveBeenLastCalledWith("2026-07-02", "2026-07-24");
  });

  it("steps across a year boundary in both directions", () => {
    const { dialog } = open({ from: "2026-12-10", to: "2026-12-12" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Next month" }));
    expect(within(dialog).getByText("January 2027")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Previous month" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Previous month" }));
    expect(within(dialog).getByText("November 2026")).toBeInTheDocument();
  });
});
