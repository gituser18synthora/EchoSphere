import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Analytics from "@/pages/tenant/Analytics";
import * as api from "@/services/api";
import * as reportApi from "@/services/reportDownload";
import { istToday } from "@/services/istTime";

vi.mock("@/services/api", () => ({
  getTenantAnalytics: vi.fn(),
  getUsageSummary: vi.fn(),
  getCurrencyRates: vi.fn(),
}));
vi.mock("@/services/reportDownload", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/services/reportDownload")>();
  return { ...actual, downloadReport: vi.fn() };
});
const toast = vi.hoisted(() => vi.fn());
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({
    user: { tenantName: "Meridian Health", tenantId: "tn-001" },
    toast,
    hasPermission: () => true, // tenant admin view — costs visible
  }),
}));

const TENANT_ANALYTICS = {
  kpis: [],
  callsSeries: [{ t: "Jul 24", calls: 5, contained: 4 }],
  containmentSeries: [{ t: "Jul 24", rate: 80 }],
  sentimentSplit: [{ label: "Neutral", value: 100 }],
  languageMix: [{ label: "English", value: 100 }],
  topIntents: [],
  knowledgeUsage: [],
  costSeries: [{ t: "Jul 24", llm: 1, tts: 1, stt: 1, telephony: 1 }],
  recommendations: [],
};

const EMPTY_QUANTITIES = {
  requests: 0, inputTokens: 0, outputTokens: 0, cachedTokens: 0, totalTokens: 0,
  characters: 0, audioSeconds: 0, costUsd: 0, missingPriceEvents: 0,
};

const USAGE_SUMMARY = {
  tenantId: "tn-001",
  period: { start: "2026-07-01T00:00:00Z", end: "2026-07-24T00:00:00Z", days: 30 },
  baseCurrency: "USD",
  totalCostUsd: 12.45,
  totalCostConverted: { INR: 1076.93 },
  missingPriceEvents: 1,
  capabilities: {
    llm: { ...EMPTY_QUANTITIES, requests: 4, inputTokens: 1000, outputTokens: 500, totalTokens: 1500, costUsd: 10 },
    embedding: { ...EMPTY_QUANTITIES, totalTokens: 800, costUsd: 0.02 },
    stt: { ...EMPTY_QUANTITIES, audioSeconds: 120, missingPriceEvents: 1 },
    tts: { ...EMPTY_QUANTITIES, characters: 640, costUsd: 2.43 },
    telephony: { ...EMPTY_QUANTITIES },
  },
  byProviderModel: [
    { capability: "llm", provider: "openai", model: "gpt-4o-mini", ...EMPTY_QUANTITIES, requests: 4, totalTokens: 1500, costUsd: 10 },
    { capability: "stt", provider: "sarvam", model: "saaras:v3", ...EMPTY_QUANTITIES, requests: 1, audioSeconds: 120, missingPriceEvents: 1 },
  ],
};

const CURRENCY_RATES = {
  baseCurrency: "USD",
  currencies: [
    { code: "USD", name: "US Dollar", symbol: "$", decimalPlaces: 2, isBase: true, hasRate: true },
    { code: "INR", name: "Indian Rupee", symbol: "₹", decimalPlaces: 2, isBase: false, hasRate: true },
    { code: "GBP", name: "British Pound", symbol: "£", decimalPlaces: 2, isBase: false, hasRate: false },
  ],
  rates: { INR: 86.5 },
};

describe("Tenant Analytics downloads", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getTenantAnalytics).mockResolvedValue(TENANT_ANALYTICS as never);
    vi.mocked(api.getUsageSummary).mockResolvedValue(USAGE_SUMMARY as never);
    vi.mocked(api.getCurrencyRates).mockResolvedValue(CURRENCY_RATES as never);
    vi.mocked(reportApi.downloadReport).mockResolvedValue("tenant-report.csv");
  });

  it("lets the tenant export Usage or AI Cost as CSV or Excel", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("Calls & containment");

    await user.selectOptions(screen.getByLabelText("Report type"), "ai_cost");
    await user.selectOptions(screen.getByLabelText("Export format"), "xlsx");
    await user.click(screen.getByRole("button", { name: "Download" }));

    expect(reportApi.downloadReport).toHaveBeenCalledWith(
      "ai_cost", "xlsx", { dateFrom: istToday(), dateTo: istToday() },
    );
  });
});

describe("Tenant Analytics usage & cost", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getTenantAnalytics).mockResolvedValue(TENANT_ANALYTICS as never);
    vi.mocked(api.getUsageSummary).mockResolvedValue(USAGE_SUMMARY as never);
    vi.mocked(api.getCurrencyRates).mockResolvedValue(CURRENCY_RATES as never);
    vi.mocked(reportApi.downloadReport).mockResolvedValue("tenant-report.csv");
  });

  it("shows per-capability usage with USD totals and a missing-pricing note", async () => {
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("AI & API usage");

    // Appears in the capability card and again in the provider drill-down.
    expect(screen.getAllByText("1,500 tokens").length).toBeGreaterThan(0);
    expect(screen.getByText("640 chars")).toBeInTheDocument();
    // USD-only display until another currency is selected.
    expect(screen.getByText("$12.45")).toBeInTheDocument();
    expect(screen.getByText(/Pricing unavailable for 1 event/)).toBeInTheDocument();
    // Unpriced provider rows say so instead of showing a fabricated zero.
    expect(screen.getByText("Pricing unavailable")).toBeInTheDocument();
  });

  it("switches to dual USD/INR display without changing the base cost", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("AI & API usage");

    await user.selectOptions(screen.getByLabelText("Display currency"), "INR");
    expect(await screen.findByText("$12.45 / ₹1,076.93")).toBeInTheDocument();
    // The stored base amount is still USD — only the rendering changed.
    expect(vi.mocked(api.getUsageSummary)).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem("echosphere.displayCurrency")).toBe("INR");
  });

  it("disables display currencies that have no configured rate", async () => {
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("AI & API usage");
    const gbp = screen.getByRole("option", { name: /GBP.*no rate/ }) as HTMLOptionElement;
    expect(gbp.disabled).toBe(true);
  });
});

describe("Tenant Analytics date filter (India days, whatever the device zone)", () => {
  /* 19:00 UTC on 23 Dec: still the 23rd in UTC and in New York, already 00:30
     on the 24th in India. "Today" and "Yesterday" are India's days — the days
     the API buckets by — so the expected keys are fixed, not read from the
     machine's own calendar. Only the clock is faked; timers keep running. */
  const NOW = "2026-12-23T19:00:00Z";
  const INDIA_TODAY = "2026-12-24";
  const INDIA_YESTERDAY = "2026-12-23";

  afterEach(() => { vi.useRealTimers(); });

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(NOW));
    vi.clearAllMocks();
    vi.mocked(api.getTenantAnalytics).mockResolvedValue(TENANT_ANALYTICS as never);
    vi.mocked(api.getUsageSummary).mockResolvedValue(USAGE_SUMMARY as never);
    vi.mocked(api.getCurrencyRates).mockResolvedValue(CURRENCY_RATES as never);
    vi.mocked(reportApi.downloadReport).mockResolvedValue("tenant-report.csv");
  });

  it("opens on India's today: KPIs, cost card and download (2026-12-24 at 2026-12-23T19:00Z)", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("Calls & containment");
    const today = { dateFrom: INDIA_TODAY, dateTo: INDIA_TODAY };
    // No click: today is the only window asked for.
    expect(vi.mocked(api.getTenantAnalytics).mock.calls).toEqual([[today]]);
    expect(api.getUsageSummary).toHaveBeenLastCalledWith(today);
    expect(screen.getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "30d" })).toHaveAttribute("aria-pressed", "false");

    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(reportApi.downloadReport).toHaveBeenCalledWith("usage", "csv", today);
    // The period is named as the India day, DD-MM-YYYY.
    expect(screen.getByText(/Current period · 24-12-2026/)).toBeInTheDocument();
  });

  it("switches to 30 days and back to Today", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("Calls & containment");

    await user.click(screen.getByRole("button", { name: "30d" }));
    await waitFor(() => expect(api.getTenantAnalytics).toHaveBeenLastCalledWith(30));
    expect(api.getUsageSummary).toHaveBeenLastCalledWith(30);
    expect(screen.getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "false");

    await user.click(screen.getByRole("button", { name: "Today" }));
    await waitFor(() => expect(api.getTenantAnalytics)
      .toHaveBeenLastCalledWith({ dateFrom: INDIA_TODAY, dateTo: INDIA_TODAY }));
  });

  it("picks India's yesterday from the calendar presets and clears back to today", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("Calls & containment");

    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    await user.click(screen.getByRole("button", { name: "Yesterday" }));
    await waitFor(() => expect(api.getTenantAnalytics)
      .toHaveBeenLastCalledWith({ dateFrom: INDIA_YESTERDAY, dateTo: INDIA_YESTERDAY }));

    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    await user.click(screen.getByRole("button", { name: "Clear dates" }));
    await waitFor(() => expect(api.getTenantAnalytics)
      .toHaveBeenLastCalledWith({ dateFrom: INDIA_TODAY, dateTo: INDIA_TODAY }));
  });

  it("refuses a range over 90 days and keeps the current one", async () => {
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    await screen.findByText("Calls & containment");
    fireEvent.click(screen.getByRole("button", { name: "Filter by date range" }));
    const firstOfMonth = () => document.querySelector<HTMLButtonElement>(".drp-day:not(.outside)")!;
    for (let i = 0; i < 5; i++) fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
    fireEvent.click(firstOfMonth());
    for (let i = 0; i < 5; i++) fireEvent.click(screen.getByRole("button", { name: "Next month" }));
    fireEvent.click(firstOfMonth());

    expect(toast).toHaveBeenCalledWith("Choose a date range of up to 90 days.", "error");
    expect(api.getTenantAnalytics).toHaveBeenCalledTimes(1);
  });

  it("shows a day without calls instead of crashing", async () => {
    vi.mocked(api.getTenantAnalytics).mockResolvedValue({ ...TENANT_ANALYTICS, languageMix: [] } as never);
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    expect(await screen.findByText("No calls in this period.")).toBeInTheDocument();
  });

  it("keeps the date filter usable after a failed request", async () => {
    vi.mocked(api.getTenantAnalytics).mockRejectedValueOnce(new Error("Boom"));
    const user = userEvent.setup();
    render(<MemoryRouter><Analytics /></MemoryRouter>);
    expect(await screen.findByText("Boom")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Today" }));
    expect(await screen.findByText("Calls & containment")).toBeInTheDocument();
  });
});
