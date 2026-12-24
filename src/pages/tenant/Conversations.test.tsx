import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Conversations from "@/pages/tenant/Conversations";
import * as api from "@/services/api";
import * as exportApi from "@/services/exportDownload";

vi.mock("@/services/api", () => ({
  listConversationsPage: vi.fn(),
  listBots: vi.fn(),
  getConversation: vi.fn(),
  flagConversation: vi.fn(),
  simulateAction: vi.fn(),
  // Cost rendering goes through the shared display-currency hook, which loads
  // the backend's rate table.
  getCurrencyRates: vi.fn(),
}));
vi.mock("@/services/exportDownload", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/services/exportDownload")>();
  return {
    ...actual,
    downloadOperationalExport: vi.fn(),
    downloadConversationTranscript: vi.fn(),
  };
});
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({ toast: vi.fn(), hasPermission: () => true }),
}));

const CONVERSATION = {
  id: "cv-001",
  botId: "bot-001",
  bot: "Billing Bot",
  channel: "voice",
  caller: "+91 ••• 1234",
  startedAt: "2026-07-24T10:00:00Z",
  durationSec: 75,
  sentiment: "negative",
  intents: ["billing_dispute"],
  contained: false,
  escalationReason: "API timeout",
  csat: 2,
  costUsd: 0.12,
  // Backend-derived: 0.12 USD over 75s = 0.096 USD/min.
  costPerMinuteUsd: 0.096,
  language: "en-IN",
  qaScore: 60,
  flagged: true,
  transcript: [],
  recording: null,
};

const DETAIL = {
  ...CONVERSATION,
  transcript: [
    { turn: 1, speaker: "bot", text: "Namaste, this is Billing Bot.", at: "2026-07-24T10:00:02.000Z", route: "workflow", latencyMs: 812 },
    { turn: 2, speaker: "user", text: "I was charged twice.", at: "2026-07-24T10:00:09.000Z", audioStartedAt: "2026-07-24T10:00:09.000Z" },
    { turn: 3, speaker: "bot", text: "Let me check that for you.", intent: "billing_dispute", confidence: 0.94, latencyMs: 640 },
  ],
  recording: null,
  characterUsage: {
    sttInputCharacters: 148,
    ttsOutputCharacters: 624,
    sttInputCharactersPerMin: 118.4,
    ttsOutputCharactersPerMin: 499.2,
  },
};

const RECORDING = {
  url: "/api/v1/conversations/cv-001/recording",
  mimeType: "audio/wav",
  durationSec: 74.5,
  sizeBytes: 2400000,
};

/* CONVERSATION.startedAt (2026-07-24T10:00:00Z) on India's clock. The page
   shows India time on every device, so the expectation is a fixed string: it
   must hold under TZ=UTC, America/New_York, Asia/Dubai and Asia/Kolkata
   alike (`pnpm test:zones`), not mirror the machine's own zone. */
const STARTED_IST = "24-07-2026 03:30:00 PM IST";

async function openDrawer(user: ReturnType<typeof userEvent.setup>) {
  render(<MemoryRouter><Conversations /></MemoryRouter>);
  await user.click(await screen.findByText("1m 15s"));
  return screen.findByRole("dialog");
}

const CURRENCY_RATES = {
  baseCurrency: "USD",
  currencies: [
    { code: "USD", name: "US Dollar", symbol: "$", decimalPlaces: 2, isBase: true, hasRate: true },
    { code: "INR", name: "Indian Rupee", symbol: "₹", decimalPlaces: 2, isBase: false, hasRate: true },
  ],
  rates: { INR: 96.5 },
};

/* The breakdown the detail endpoint returns: rebuilt server-side from the
   call's usage events and the rate snapshot recorded at the time. */
const COST = {
  sessionId: "vs_test",
  baseCurrency: "USD",
  totalUsd: "0.120000",
  displayCurrency: "USD",
  displayTotal: "0.120000",
  displayRate: null,
  byCapability: {
    tts: { label: "Text to speech", costUsd: "0.100000" },
    llm: { label: "Language model", costUsd: "0.020000" },
  },
  lines: [
    {
      capability: "tts", capabilityLabel: "Text to speech", provider: "elevenlabs",
      model: "eleven_flash_v2_5", voice: null, component: "characters",
      componentLabel: "Characters", quantity: "2000", unit: "per_1k_characters",
      unitPrice: "0.05", rateCurrency: "USD", fxRate: null, costUsd: "0.100000",
      priced: true, note: null,
    },
    {
      capability: "telephony", capabilityLabel: "Telephony", provider: "freeswitch",
      model: "", voice: null, component: "call_seconds", componentLabel: "Call time",
      quantity: "75", unit: "", unitPrice: "0", rateCurrency: "USD", fxRate: null,
      costUsd: "0", priced: false,
      note: "No active price configured — usage recorded but not costed.",
    },
  ],
  unpriced: ["telephony:freeswitch:call_seconds"],
  eventCount: 3,
  highCost: false,
  highCostThresholdUsd: "0.5",
  storedTotalUsd: "0.120000",
  reconciled: true,
};

/** One server page of the list, as `listConversationsPage` resolves it. */
function pageOf(items: object[], meta: { total?: number; totalPages?: number; counts?: object } = {}) {
  return {
    items,
    meta: {
      page: 1, pageSize: 50, total: meta.total ?? items.length, totalPages: meta.totalPages ?? 1,
      counts: meta.counts ?? { all: items.length, escalated: 0, flagged: 0, negative: 0 },
    },
  } as never;
}
const BOTS = [{ id: "bot-001", name: "Billing Bot" }, { id: "bot-002", name: "Sales Bot" }] as never;

describe("Tenant conversation review", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([CONVERSATION]));
    vi.mocked(api.listBots).mockResolvedValue(BOTS);
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, cost: COST } as never);
    vi.mocked(api.getCurrencyRates).mockResolvedValue(CURRENCY_RATES as never);
    vi.mocked(exportApi.downloadOperationalExport).mockResolvedValue("conversations.xlsx");
    vi.mocked(exportApi.downloadConversationTranscript).mockResolvedValue("transcript.csv");
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it("opens a directly linked conversation even when it is outside the listed page", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([]));
    render(<MemoryRouter initialEntries={["/t/conversations?conversationId=cv-001"]}><Conversations /></MemoryRouter>);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("cv-001")).toBeInTheDocument();
    expect(await within(dialog).findByText("Namaste, this is Billing Bot.")).toBeInTheDocument();
    expect(api.getConversation).toHaveBeenCalledWith("cv-001");
  });

  it("removes the conversation link on close while preserving other query parameters", async () => {
    const user = userEvent.setup();
    function LocationProbe() {
      return <output data-testid="location-search">{useLocation().search}</output>;
    }
    render(
      <MemoryRouter initialEntries={["/t/conversations?conversationId=cv-001&keep=1"]}>
        <Conversations /><LocationProbe />
      </MemoryRouter>,
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Close panel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByTestId("location-search")).toHaveTextContent("?keep=1");
  });

  it("shows a retryable error when a direct conversation link is unavailable", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getConversation).mockRejectedValueOnce(new Error("Conversation not found."));
    render(<MemoryRouter initialEntries={["/t/conversations?conversationId=cv-001"]}><Conversations /></MemoryRouter>);
    expect(await screen.findByText("Conversation not found.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("cv-001")).toBeInTheDocument();
  });

  it("shows the call date in India time (DD-MM-YYYY) and hides the QA score column", async () => {
    render(<MemoryRouter><Conversations /></MemoryRouter>);

    expect(await screen.findByText(STARTED_IST)).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /QA score/i })).not.toBeInTheDocument();
  });

  it("shows per-call STT and TTS character rates in details", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);

    expect(await within(dialog).findByText("Avg STT Input Characters / Min")).toBeInTheDocument();
    expect(within(dialog).getByText("118.4")).toBeInTheDocument();
    expect(within(dialog).getByText("148 input characters")).toBeInTheDocument();
    expect(within(dialog).getByText("Avg TTS Output Characters / Min")).toBeInTheDocument();
    expect(within(dialog).getByText("499.2")).toBeInTheDocument();
    expect(within(dialog).getByText("624 output characters")).toBeInTheDocument();
  });

  it("keeps the combined Date / Time & Duration column immediately before Cost", async () => {
    render(<MemoryRouter><Conversations /></MemoryRouter>);

    const headers = (await screen.findAllByRole("columnheader")).map((h) => h.textContent?.trim());
    // One combined call-timing column, directly before the cost column.
    const at = headers.indexOf("Date / Time & Duration");
    expect(at).toBeGreaterThan(-1);
    expect(headers[at + 1]).toMatch(/^Cost \(USD\)/);
    expect(headers.filter((h) => h === "Date / Time & Duration")).toHaveLength(1);

    // "24-07-2026 03:30:00 PM IST" on the first line (India time, from the
    // call's own startedAt — not the device's zone), the labelled duration on
    // the second — same cell.
    const dateTime = screen.getByText(STARTED_IST);
    const duration = screen.getByText("1m 15s");
    expect(dateTime.closest("td")).toBe(duration.closest("td"));
    expect(screen.getByText(/^Duration:/)).toBeInTheDocument();
    // The machine-readable value is the instant the API returned.
    expect(dateTime.closest("time")).toHaveAttribute("datetime", CONVERSATION.startedAt);
  });

  it("sorts by Date / Time & Duration both ways through the API", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("1m 15s");

    const header = () => screen.getByRole("columnheader", { name: "Date / Time & Duration" });

    // The chevron's slot is reserved (hidden) before any sort, so the column
    // cannot widen and shift the table when sorting starts.
    expect(header().querySelector("svg")!.style.visibility).toBe("hidden");

    // The list is one page of many: the order is asked of the server, which
    // sorts every call, instead of reordering the rows that happen to be shown.
    await user.click(header());
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ sortBy: "startedAt", sortDir: "asc", page: 1 }),
    ));
    expect(header()).toHaveAttribute("aria-sort", "ascending");
    expect(header().querySelector("svg")!.style.visibility).toBe("visible");

    await user.click(header());
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ sortBy: "startedAt", sortDir: "desc" }),
    ));
    expect(header()).toHaveAttribute("aria-sort", "descending");
  });

  it("pages through every call instead of stopping at the first page", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(
      pageOf([CONVERSATION], { total: 120, totalPages: 3, counts: { all: 120, escalated: 7, flagged: 2, negative: 5 } }),
    );
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("1m 15s");

    expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, pageSize: 50 }));
    const paging = screen.getByLabelText("Pagination");
    expect(within(paging).getByText("Page 1 of 3")).toBeInTheDocument();
    expect(within(paging).getByText("1–50 of 120")).toBeInTheDocument();
    expect(within(paging).getByRole("button", { name: "Previous" })).toBeDisabled();

    await user.click(within(paging).getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 })));
    expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();

    // A different page size starts again from the first page.
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1, pageSize: 100 }),
    ));
  });

  it("filters by tab, bot and search on the server, with counts for the whole result", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(
      pageOf([CONVERSATION], { total: 120, totalPages: 3, counts: { all: 120, escalated: 7, flagged: 2, negative: 5 } }),
    );
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("1m 15s");

    // Tab counts are the server's totals, not a tally of the rows on screen.
    expect(screen.getByRole("tab", { name: /All/ })).toHaveTextContent("120");
    expect(screen.getByRole("tab", { name: /Escalated/ })).toHaveTextContent("7");
    expect(screen.getByRole("tab", { name: /Negative sentiment/ })).toHaveTextContent("5");

    await user.click(within(screen.getByLabelText("Pagination")).getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 })));

    // Each filter is sent to the API and goes back to the first page.
    await user.click(screen.getByRole("tab", { name: /Escalated/ }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ contained: false, page: 1 }),
    ));
    await user.click(screen.getByRole("tab", { name: /Flagged/ }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ flagged: true }),
    ));
    expect(vi.mocked(api.listConversationsPage).mock.lastCall![0]).not.toHaveProperty("contained");
    await user.click(screen.getByRole("tab", { name: /Negative sentiment/ }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ sentiment: "negative" }),
    ));

    // The bot list is the tenant's bots, not only those on the fetched page.
    await user.selectOptions(screen.getByLabelText("Filter by bot"), "bot-002");
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ botId: "bot-002", sentiment: "negative", page: 1 }),
    ));

    await user.type(screen.getByLabelText("Search conversations"), "  cv_abc ");
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: "cv_abc", botId: "bot-002", page: 1 }),
    ));
  });

  it.each([
    [35, "35 sec"],
    [0, "0 sec"],
    [134, "2m 14s"],
    [3932, "1h 05m 32s"],
  ])("renders a %i second call as %s", async (durationSec, expected) => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([{ ...CONVERSATION, durationSec }]));
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    expect(await screen.findByText(expected)).toBeInTheDocument();
  });

  /** Walk the picker's calendar back to the month with the given title. */
  async function gotoMonth(user: ReturnType<typeof userEvent.setup>, title: string) {
    const dialog = await screen.findByRole("dialog", { name: "Choose date range" });
    for (let hops = 0; hops < 48 && !within(dialog).queryByText(title); hops++) {
      await user.click(within(dialog).getByRole("button", { name: "Previous month" }));
    }
    expect(within(dialog).getByText(title)).toBeInTheDocument();
    return dialog;
  }

  it("shows an instant late on the UTC evening under the next India day: 2026-12-23T18:30:00Z is 24-12-2026 12:00:00 AM IST", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([
      { ...CONVERSATION, id: "cv-midnight", startedAt: "2026-12-23T18:30:00Z" },
      { ...CONVERSATION, id: "cv-before", startedAt: "2026-12-23T18:29:59Z" },
    ]));
    render(<MemoryRouter><Conversations /></MemoryRouter>);

    // The first instant of India's 24 December, and the last of its 23rd.
    const midnight = await screen.findByText("24-12-2026 12:00:00 AM IST");
    expect(midnight.closest("time")).toHaveAttribute("datetime", "2026-12-23T18:30:00Z");
    expect(screen.getByText("23-12-2026 11:59:59 PM IST")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Invalid Date/);
  });

  it("shows the empty mark, never 'Invalid Date', for a call without a start time", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([{ ...CONVERSATION, startedAt: "" }]));
    render(<MemoryRouter><Conversations /></MemoryRouter>);

    const duration = await screen.findByText("1m 15s");
    expect(within(duration.closest("td")!).getByText("—")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Invalid Date/);
  });

  it("filters 'Today' as India's day: at 2026-12-23T19:00:00Z it sends dateFrom = dateTo = 2026-12-24", async () => {
    // 19:00 UTC on the 23rd is still the 23rd in UTC and New York, and already
    // 00:30 on the 24th in India. Only the clock is faked, so timers still run.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-23T19:00:00Z"));
    try {
      const user = userEvent.setup();
      render(<MemoryRouter><Conversations /></MemoryRouter>);
      await screen.findByText("1m 15s");

      await user.click(screen.getByRole("button", { name: "Filter by date range" }));
      const dialog = await screen.findByRole("dialog", { name: "Choose date range" });
      // The calendar opens on India's month and allows India's today, not later.
      expect(within(dialog).getByText("December 2026")).toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: "24 December 2026" })).toBeEnabled();
      expect(within(dialog).getByRole("button", { name: "25 December 2026" })).toBeDisabled();
      await user.click(within(dialog).getByRole("button", { name: "Today" }));

      await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({
        dateFrom: "2026-12-24",
        dateTo: "2026-12-24",
      })));
      expect(screen.getByRole("button", { name: "Filter by date range" })).toHaveTextContent("24-12-2026");

      // The export asks for the same India day.
      await user.click(screen.getByRole("button", { name: "Export" }));
      expect(exportApi.downloadOperationalExport).toHaveBeenCalledWith(
        "conversations",
        expect.any(String),
        expect.objectContaining({ dateFrom: "2026-12-24", dateTo: "2026-12-24" }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("filters by date range through the API as India calendar days (bare YYYY-MM-DD), not the device's local instants", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("1m 15s");

    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    const dialog = await gotoMonth(user, "July 2026");
    await user.click(within(dialog).getByRole("button", { name: "20 July 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "24 July 2026" }));

    // The picked India days are sent as they are, both ends included: the API
    // reads a bare day as that whole India day, so the range selects exactly
    // the calls the page displays under those dates on every device.
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({
      dateFrom: "2026-07-20",
      dateTo: "2026-07-24",
    })));
    // The trigger echoes the committed range and the popover is gone.
    expect(screen.getByRole("button", { name: "Filter by date range" })).toHaveTextContent("20-07-2026 – 24-07-2026");
    expect(screen.queryByRole("dialog", { name: "Choose date range" })).not.toBeInTheDocument();

    // The same window travels with the export.
    await user.click(screen.getByRole("button", { name: "Export" }));
    expect(exportApi.downloadOperationalExport).toHaveBeenCalledWith(
      "conversations",
      expect.any(String),
      expect.objectContaining({ dateFrom: "2026-07-20", dateTo: "2026-07-24" }),
    );

    // Clearing goes back to an unbounded window.
    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    await user.click(await screen.findByRole("button", { name: "Clear dates" }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({
      dateFrom: undefined,
      dateTo: undefined,
    })));
    expect(screen.getByRole("button", { name: "Filter by date range" })).toHaveTextContent("All dates");
  });

  it("supports single-day ranges (one India day, both ends equal) and never sends an inverted one", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("1m 15s");

    // Clicking the same day twice = that whole day.
    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    let dialog = await gotoMonth(user, "July 2026");
    await user.click(within(dialog).getByRole("button", { name: "24 July 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "24 July 2026" }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(expect.objectContaining({
      dateFrom: "2026-07-24",
      dateTo: "2026-07-24",
    })));
    expect(screen.getByRole("button", { name: "Filter by date range" })).toHaveTextContent("24-07-2026");

    // Picking the earlier day second swaps the ends instead of asking the API
    // for a range it would reject with a 422 (blanking the table).
    await user.click(screen.getByRole("button", { name: "Filter by date range" }));
    dialog = await screen.findByRole("dialog", { name: "Choose date range" });
    await user.click(within(dialog).getByRole("button", { name: "24 July 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "20 July 2026" }));
    await waitFor(() => expect(api.listConversationsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ dateFrom: "2026-07-20", dateTo: "2026-07-24" }),
    ));

    // Every request carries bare India days in order (a single day has both
    // ends equal: the ends are inclusive days now, not first/last instants).
    for (const call of vi.mocked(api.listConversationsPage).mock.calls) {
      const { dateFrom: start, dateTo: end } = call[0] ?? {};
      for (const day of [start, end]) if (day) expect(day).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      if (start && end) expect(start <= end).toBe(true);
    }
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("exports current filters and offers the conversation download menu", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    expect((await screen.findAllByText("Billing Bot")).length).toBeGreaterThan(0);

    await user.click(screen.getByRole("tab", { name: /Escalated/ }));
    await user.type(screen.getByLabelText("Search conversations"), "billing");
    await user.selectOptions(screen.getByLabelText("Filter by bot"), "bot-001");
    await user.selectOptions(screen.getByLabelText("Export format"), "xlsx");
    await user.click(screen.getByRole("button", { name: "Export" }));

    expect(exportApi.downloadOperationalExport).toHaveBeenCalledWith(
      "conversations",
      "xlsx",
      expect.objectContaining({ search: "billing", botId: "bot-001", contained: false }),
    );

    await user.click(screen.getByText("1m 15s"));
    const dialog = await screen.findByRole("dialog");
    const download = within(dialog).getByRole("button", { name: "Download conversation" });
    expect(download).toHaveTextContent("Download");
    await user.click(download);
    // MenuButton portals its popup to document.body so it cannot be clipped by
    // the drawer's overflow boundary; query the popup at screen scope.
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Conversation as PDF", "Conversation as text", "Transcript as CSV", "Transcript as Excel",
    ]);
    await user.click(screen.getByRole("menuitem", { name: "Conversation as PDF" }));
    expect(exportApi.downloadConversationTranscript).toHaveBeenCalledWith("cv-001", "pdf");

    await waitFor(() => expect(download).toBeEnabled());
    await user.click(download);
    await user.click(screen.getByRole("menuitem", { name: "Transcript as CSV" }));
    expect(exportApi.downloadConversationTranscript).toHaveBeenLastCalledWith("cv-001", "csv");

    // Downloads live in one place: the overflow menu keeps only QA actions.
    await user.click(within(dialog).getByRole("button", { name: "More actions" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Remove flag", "Add comment",
    ]);
  });

  it("locks the download menu while a conversation file is being prepared", async () => {
    const user = userEvent.setup();
    let finish: (filename: string) => void = () => {};
    vi.mocked(exportApi.downloadConversationTranscript).mockImplementationOnce(
      () => new Promise<string>((resolve) => { finish = resolve; }),
    );
    const dialog = await openDrawer(user);
    const download = within(dialog).getByRole("button", { name: "Download conversation" });

    await user.click(download);
    await user.click(screen.getByRole("menuitem", { name: "Conversation as text" }));
    expect(exportApi.downloadConversationTranscript).toHaveBeenCalledWith("cv-001", "txt");
    expect(download).toBeDisabled();

    finish("echosphere-conversation-cv-001.txt");
    await waitFor(() => expect(download).toBeEnabled());
  });

  it("shows how a transfer ended, apart from the fact that one was asked for", async () => {
    const transfer = {
      requested: true, outcome: "agent_busy", label: "Agent busy", connected: false, reason: null,
      reasonLabel: null, hangupCause: "USER_BUSY", endedBy: null, inProgress: false, updatedAt: null,
    };
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, transfer } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const shown = await within(dialog).findByTestId("transfer-outcome");
    expect(shown).toHaveTextContent("Transfer to agent: Agent busy");
    expect(shown).toHaveTextContent("Telephony cause: USER BUSY");
    expect(shown.className).toContain("callout-warning");
  });

  it("says when the outcome of a transfer is not known, and why", async () => {
    const transfer = {
      requested: true, outcome: "unconfirmed", label: "Outcome not confirmed", connected: null,
      reason: "monitor_disconnected", reasonLabel: "The telephony event feed was lost during the transfer",
      hangupCause: null, endedBy: null, inProgress: false, updatedAt: null,
    };
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, transfer } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const shown = await within(dialog).findByTestId("transfer-outcome");
    expect(shown).toHaveTextContent("Outcome not confirmed");
    expect(shown).toHaveTextContent("The telephony event feed was lost during the transfer");
    expect(shown.className).toContain("callout-info");
  });

  it("shows no transfer line for a call that asked for none", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await within(dialog).findByText("Namaste, this is Billing Bot.");
    expect(within(dialog).queryByTestId("transfer-outcome")).not.toBeInTheDocument();
  });

  it("loads the transcript from the detail endpoint with speakers, order and timestamps", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);

    // The display currency is passed so the breakdown comes back converted.
    expect(api.getConversation).toHaveBeenCalledWith("cv-001", "USD");
    expect(await within(dialog).findByText("Namaste, this is Billing Bot.")).toBeInTheDocument();
    expect(within(dialog).getByText("I was charged twice.")).toBeInTheDocument();
    expect(within(dialog).getByText("Let me check that for you.")).toBeInTheDocument();

    // Chronological order as rendered.
    const bubbles = [...dialog.querySelectorAll(".transcript-text")].map((b) => b.textContent);
    expect(bubbles).toEqual([
      "Namaste, this is Billing Bot.",
      "I was charged twice.",
      "Let me check that for you.",
    ]);
    // Speaker alignment and per-turn detail.
    expect(dialog.querySelectorAll(".conversation-turn.bot")).toHaveLength(2);
    expect(dialog.querySelectorAll(".conversation-turn.user")).toHaveLength(1);
    expect(within(dialog).getByText("billing_dispute", { selector: "code" })).toBeInTheDocument();
    expect(within(dialog).getByText(/640ms/)).toBeInTheDocument();
    // Stored transcript uses the same in-bubble MM:SS.xx clock as Testing:
    // minute and second of India's wall clock (10:00:02Z is 15:30:02 IST, so
    // the minute is 30 on every device, not the UTC minute 00).
    const times = [...dialog.querySelectorAll(".transcript-bubble time")];
    expect(times.map((time) => time.textContent)).toEqual(["30:02.00", "30:09.00"]);
    // Hovering gives the whole India date and time, not the raw UTC string.
    expect(times.map((time) => time.getAttribute("title"))).toEqual([
      "24-07-2026 03:30:02 PM IST",
      "24-07-2026 03:30:09 PM IST",
    ]);
    expect(times.every((time) => time.closest(".transcript-bubble"))).toBe(true);
  });

  it("shows an empty state when no turns were captured", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, transcript: [] } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText("No transcript captured")).toBeInTheDocument();
  });

  it("surfaces a transcript loading error with retry", async () => {
    vi.mocked(api.getConversation).mockRejectedValueOnce(new Error("boom"));
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/boom/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /try again|retry/i }));
    expect(await within(dialog).findByText("Namaste, this is Billing Bot.")).toBeInTheDocument();
  });

  it("shows a graceful note instead of a player when there is no recording", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/No call recording is available/)).toBeInTheDocument();
    expect(dialog.querySelector("audio")).toBeNull();
  });

  it("fetches the recording with authorization and renders the player", async () => {
    localStorage.setItem("echosphere.token", "jwt-token");
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, recording: RECORDING } as never);
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      headers: new Headers({ "content-type": "audio/wav" }),
      blob: async () => new Blob([new Uint8Array([82, 73, 70, 70])], { type: "audio/wav" }),
    });
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = vi.fn(() => "blob:recording");
    URL.revokeObjectURL = vi.fn();

    const user = userEvent.setup();
    const dialog = await openDrawer(user);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      RECORDING.url,
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer jwt-token" }) }),
    ));
    const audio = await waitFor(() => {
      const el = dialog.querySelector("audio");
      expect(el).not.toBeNull();
      return el as HTMLAudioElement;
    });
    expect(audio).toHaveAttribute("controls");
    expect(audio.getAttribute("src")).toBe("blob:recording");
    expect(within(dialog).getByRole("button", { name: "Download" })).toBeInTheDocument();
  });

  it("shows an actionable error when the recording file is gone", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, recording: RECORDING } as never);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      headers: new Headers({ "content-type": "application/json" }),
    }));
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/no longer available/)).toBeInTheDocument();
    expect(dialog.querySelector("audio")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("plays both speakers at their recording offsets and highlights manual seeking", async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL,
      transcript: [
        { ...DETAIL.transcript[0], at: "2026-07-24T10:02:44Z" },
        { ...DETAIL.transcript[1], at: "2026-07-24T10:03:22Z", audioStartedAt: "2026-07-24T10:03:19Z" },
        DETAIL.transcript[2],
      ],
      recording: { ...RECORDING, durationSec: 300, startedAt: "2026-07-24T10:00:10Z", timingSource: "recording" },
    } as never);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, headers: new Headers({ "content-type": "audio/wav" }), blob: async () => new Blob(["audio"]) }));
    URL.createObjectURL = vi.fn(() => "blob:seek");
    URL.revokeObjectURL = vi.fn();
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const audio = await waitFor(() => {
      expect(dialog.querySelector("audio")).not.toBeNull();
      return dialog.querySelector("audio")!;
    });
    Object.defineProperties(audio, { readyState: { value: 1 }, duration: { value: 300 } });
    fireEvent.loadedMetadata(audio);
    expect(play).not.toHaveBeenCalled();
    const caller = within(dialog).getByRole("button", { name: /Play user message at 03:09.00/ });
    expect(caller.querySelector("time")).toHaveTextContent("03:12.00");
    expect(caller.querySelector("time")).toHaveAttribute("dateTime", "2026-07-24T10:03:22Z");
    const bot = within(dialog).getByRole("button", { name: /Play bot message at 02:34.00/ });
    await user.click(caller);
    expect(audio.currentTime).toBe(189);
    expect(play).toHaveBeenCalledTimes(1);
    expect(caller).toHaveAttribute("aria-current", "true");
    // Repeated click on the same turn must seek again, including keyboard use.
    audio.currentTime = 200;
    caller.focus();
    await user.keyboard("{Enter}");
    expect(audio.currentTime).toBe(189);
    await user.click(bot);
    expect(audio.currentTime).toBe(154);
    expect(play).toHaveBeenCalledTimes(3);
    audio.currentTime = 195;
    fireEvent.timeUpdate(audio);
    expect(caller).toHaveAttribute("aria-current", "true");
    expect(bot).not.toHaveAttribute("aria-current");
    expect(within(dialog).getByText("Let me check that for you.").closest("button")).toBeNull();
    expect(dialog.querySelectorAll("audio")).toHaveLength(1);
  });

  it("queues the latest transcript click until audio metadata arrives and handles blocked playback", async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockRejectedValue(new Error("NotAllowedError"));
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, recording: RECORDING } as never);
    let finishFetch!: (response: unknown) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { finishFetch = resolve; })));
    URL.createObjectURL = vi.fn(() => "blob:pending-seek");
    URL.revokeObjectURL = vi.fn();
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await user.click(await within(dialog).findByRole("button", { name: /Play bot message at 00:02.00/ }));
    await user.click(within(dialog).getByRole("button", { name: /Play user message at 00:09.00/ }));
    expect(play).not.toHaveBeenCalled();
    finishFetch({ ok: true, headers: new Headers({ "content-type": "audio/wav" }), blob: async () => new Blob(["audio"]) });
    const audio = await waitFor(() => {
      expect(dialog.querySelector("audio")).not.toBeNull();
      return dialog.querySelector("audio")!;
    });
    expect(play).not.toHaveBeenCalled();
    Object.defineProperties(audio, { readyState: { value: 1 }, duration: { value: 74.5 } });
    fireEvent.loadedMetadata(audio);
    expect(audio.currentTime).toBe(9);
    await within(dialog).findByText(/Playback could not start/);
    expect(play).toHaveBeenCalledTimes(1);
    fireEvent.loadedMetadata(audio);
    expect(play).toHaveBeenCalledTimes(1);
    await user.click(within(dialog).getByRole("button", { name: "Close panel" }));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:pending-seek");
  });

  it("does not replay a stale request after a failed load, retry, or drawer reopen", async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, recording: RECORDING } as never);
    let failFetch!: (error: Error) => void;
    const response = () => ({ ok: true, headers: new Headers({ "content-type": "audio/wav" }), blob: async () => new Blob(["audio"]) });
    vi.stubGlobal("fetch", vi.fn()
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { failFetch = reject; }))
      .mockImplementation(async () => response()));
    URL.createObjectURL = vi.fn(() => "blob:retry");
    URL.revokeObjectURL = vi.fn();
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await user.click(await within(dialog).findByRole("button", { name: /Play user message at/ }));
    failFetch(new Error("Network unavailable"));
    await user.click(await within(dialog).findByRole("button", { name: "Retry" }));
    const audio = await waitFor(() => {
      expect(dialog.querySelector("audio")).not.toBeNull();
      return dialog.querySelector("audio")!;
    });
    Object.defineProperties(audio, { readyState: { value: 1 }, duration: { value: 74.5 } });
    fireEvent.loadedMetadata(audio);
    expect(play).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: /Play user message at/ }));
    expect(audio.currentTime).toBe(9);
    expect(play).toHaveBeenCalledTimes(1);
    await user.click(within(dialog).getByRole("button", { name: "Close panel" }));
    await user.click(screen.getByText("1m 15s"));
    const reopened = await screen.findByRole("dialog");
    const nextAudio = await waitFor(() => {
      expect(reopened.querySelector("audio")).not.toBeNull();
      return reopened.querySelector("audio")!;
    });
    Object.defineProperties(nextAudio, { readyState: { value: 1 }, duration: { value: 74.5 } });
    fireEvent.loadedMetadata(nextAudio);
    expect(play).toHaveBeenCalledTimes(1);
    expect(nextAudio.currentTime).toBe(0);
  });

  it("ignores an older play rejection after a newer message has started", async () => {
    let rejectFirst!: (error: Error) => void;
    vi.spyOn(HTMLMediaElement.prototype, "play")
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectFirst = reject; }))
      .mockResolvedValue();
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, recording: RECORDING } as never);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, headers: new Headers({ "content-type": "audio/wav" }), blob: async () => new Blob(["audio"]) }));
    URL.createObjectURL = vi.fn(() => "blob:play-race");
    URL.revokeObjectURL = vi.fn();
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const audio = await waitFor(() => {
      expect(dialog.querySelector("audio")).not.toBeNull();
      return dialog.querySelector("audio")!;
    });
    Object.defineProperties(audio, { readyState: { value: 1 }, duration: { value: 74.5 } });
    await user.click(within(dialog).getByRole("button", { name: /Play bot message at/ }));
    await user.click(within(dialog).getByRole("button", { name: /Play user message at/ }));
    rejectFirst(new Error("Earlier playback failed"));
    await waitFor(() => expect(audio.currentTime).toBe(9));
    expect(within(dialog).queryByText(/Playback could not start/)).not.toBeInTheDocument();
  });
});

describe("Conversation costing display", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([CONVERSATION]));
    vi.mocked(api.listBots).mockResolvedValue(BOTS);
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, cost: COST } as never);
    vi.mocked(api.getCurrencyRates).mockResolvedValue(CURRENCY_RATES as never);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it("stacks the metered total and per-minute rate in one cost column", async () => {
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    expect(await screen.findByRole("columnheader", { name: /Cost \(USD\)/ })).toBeInTheDocument();
    // Total on the first line, the backend-derived rate on the second — both
    // rendered as given, in the same cell.
    const total = screen.getByText("$0.12");
    const perMin = screen.getByText("$0.096");
    expect(total.closest("td")).toBe(perMin.closest("td"));
    expect(screen.getByText(/^Total:/)).toBeInTheDocument();
    expect(screen.getByText(/^Per min:/)).toBeInTheDocument();
  });

  it("shows a dash, not a rate, for a call that never connected", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(
      pageOf([{ ...CONVERSATION, durationSec: 0, costUsd: 0, costPerMinuteUsd: null }]),
    );
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("0 sec");
    expect(screen.getByText(/^Per min:/)).toHaveTextContent("Per min: —");
  });

  it("renders the list, recording row and breakdown from ONE backend total", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    // 0.12 formatted identically wherever it appears — the client never
    // recomputes it, so the three places cannot disagree.
    const shown = await within(dialog).findAllByText("$0.12");
    expect(shown.length).toBeGreaterThan(1);
    expect(within(dialog).getByText("Cost breakdown")).toBeInTheDocument();
  });

  it("converts to the selected currency using the backend rate", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Conversations /></MemoryRouter>);
    await screen.findByText("$0.12");
    await user.selectOptions(await screen.findByLabelText("Display currency"), "INR");

    // 0.12 USD × 96.5 = ₹11.58, and the column header follows the selection.
    expect(await screen.findByRole("columnheader", { name: /Cost \(INR\)/ })).toBeInTheDocument();
    expect(screen.getByText("₹11.58")).toBeInTheDocument();
    expect(screen.queryByText("$0.12")).not.toBeInTheDocument();
  });

  it("re-requests the breakdown when the display currency changes", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await within(dialog).findByText("Cost breakdown");
    await user.selectOptions(screen.getByLabelText("Display currency"), "INR");
    await waitFor(() =>
      expect(api.getConversation).toHaveBeenCalledWith("cv-001", "INR"),
    );
  });

  it("itemises components, rates and unpriced usage on demand", async () => {
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await user.click(await within(dialog).findByRole("button", { name: "Details" }));

    expect(within(dialog).getByText("elevenlabs / eleven_flash_v2_5")).toBeInTheDocument();
    expect(within(dialog).getByText(/per 1k characters/)).toBeInTheDocument();
    expect(within(dialog).getByText("2,000")).toBeInTheDocument();
    // An unpriced component is shown with its reason, never hidden.
    expect(within(dialog).getByText(/No active price configured/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Not costed \(no configured price\)/)).toBeInTheDocument();
    // Rounding is stated rather than left for the reader to infer.
    expect(within(dialog).getByText(/4 decimal places/)).toBeInTheDocument();
  });

  it("flags an unusually expensive call instead of rendering it as normal", async () => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([{ ...CONVERSATION, costUsd: 0.9 }]));
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL, costUsd: 0.9,
      cost: { ...COST, totalUsd: "0.900000", storedTotalUsd: "0.900000", highCost: true },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/Unusually high/)).toBeInTheDocument();
  });

  it("warns when the stored total and the recomputed sum disagree", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      cost: { ...COST, storedTotalUsd: "0.050000", reconciled: false },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await user.click(await within(dialog).findByRole("button", { name: "Details" }));
    expect(within(dialog).getByText(/Stored total differs/)).toBeInTheDocument();
  });

  it("degrades quietly when a call has no metered usage", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL, costUsd: 0,
      cost: { ...COST, totalUsd: "0", byCapability: {}, lines: [], eventCount: 0 },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/No metered usage recorded/)).toBeInTheDocument();
  });
});

describe("AI call summary display", () => {
  const SUMMARY = {
    status: "completed",
    callOutcome: "promise_to_pay",
    summary: "Customer cannot pay today and committed to paying ₹2,000 on Monday.",
    customerIntent: "delay_payment",
    customerSentiment: "cooperative",
    customerCommitments: [
      { type: "payment", description: "pay two thousand on Monday", amount: 2000, currency: "INR", dueDate: "2026-08-10", status: "promised" },
    ],
    objections: [],
    importantFacts: ["Customer gets salary on the 10th"],
    resolvedItems: ["identity_confirmation"],
    unresolvedItems: ["remaining_balance"],
    missingSlots: ["payment_method"],
    nextBestAction: { action: "follow_up_on_commitment", reason: "Open commitment", priority: "medium", recommendedAt: "2026-08-10T04:30:00Z" },
    followUpRequired: true,
    followUpAt: "2026-08-10T04:30:00Z",
    confidence: 0.92,
    generatedAt: "2026-08-07T12:00:00Z",
    error: null,
  };

  beforeEach(() => {
    vi.mocked(api.listConversationsPage).mockResolvedValue(pageOf([CONVERSATION]));
    vi.mocked(api.listBots).mockResolvedValue(BOTS);
  });

  it("renders summary, outcome, next action, commitments and pending items", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, summary: SUMMARY } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText("AI call summary")).toBeInTheDocument();
    expect(within(dialog).getByText(/committed to paying ₹2,000 on Monday/)).toBeInTheDocument();
    expect(within(dialog).getByText("promise to pay")).toBeInTheDocument();
    expect(within(dialog).getByText("follow up on commitment")).toBeInTheDocument();
    expect(within(dialog).getByText(/pay two thousand on Monday/)).toBeInTheDocument();
    // A due day is a calendar day (DD-MM-YYYY); the recommended time is an
    // instant on India's clock (04:30Z is 10:00 AM IST).
    expect(within(dialog).getByText(/\(due 10-08-2026\)/)).toBeInTheDocument();
    expect(within(dialog).getByText("by 10-08-2026 10:00:00 AM IST")).toBeInTheDocument();
    expect(within(dialog).getByText("remaining balance")).toBeInTheDocument();
    expect(within(dialog).getByText("Follow-up")).toBeInTheDocument();
  });

  it("renders the configured structured summary fields with their values", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      summary: {
        ...SUMMARY,
        structuredFields: {
          call_customer: "Yes",
          reach_customer_location: "Yes",
          hand_over_product: "Yes",
          hand_over_to: "security_guard",
          call_cx: null,
        },
        structuredFieldSources: { call_customer: "workflow", hand_over_to: "workflow" },
      },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const section = await within(dialog).findByTestId("structured-summary");
    expect(within(section).getByText("Structured summary")).toBeInTheDocument();
    expect(within(section).getByText("hand over to")).toBeInTheDocument();
    expect(within(section).getByText("security guard")).toBeInTheDocument();
    expect(within(section).getAllByText("Yes")).toHaveLength(3);
    expect(within(section).getByText("not determined")).toBeInTheDocument();
  });

  it("renders pickup, address and refund fields with supporting customer quotes", async () => {
    const address = "Flat B_21, Lotus Apartments, Sector 62, Noida, Uttar Pradesh 201301";
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      summary: {
        ...SUMMARY,
        structuredFields: {
          already_picked_up: "Yes", address_update_status: "requested",
          address_change_requested: "Yes", updated_address: address,
          address_update_date: "2026-10-26", refund_status: "status_inquiry",
          refund_requested: "Yes",
        },
        structuredFieldLabels: {
          already_picked_up: "Device already collected", updated_address: "Updated address (customer provided)",
          refund_status: "Refund status (customer reported)",
        },
        structuredFieldSources: { already_picked_up: "analysis", refund_status: "analysis" },
        structuredFieldEvidence: { already_picked_up: "Pickup ho chuka hai.", refund_status: "Refund kab milega?" },
        structuredFieldDisplay: { address_update_date: "26 Oct 2026", updated_address: address },
      },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const section = await within(dialog).findByTestId("structured-summary");
    expect(within(section).getByText("Device already collected")).toBeInTheDocument();
    expect(within(section).getByText(address)).toBeInTheDocument();
    expect(within(section).getByText("status inquiry")).toBeInTheDocument();
    expect(within(section).getByText("Customer: “Pickup ho chuka hai.”")).toBeInTheDocument();
    expect(within(section).getByText("Customer: “Refund kab milega?”")).toBeInTheDocument();
    expect(within(section).getByText("26 Oct 2026")).toBeInTheDocument();
  });

  it("shows normalized date/time fields in their display form, keeping the value on hover", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      summary: {
        ...SUMMARY,
        structuredFields: { appointment_date: "2026-10-20", appointment_time: "17:00", callback_time: null },
        structuredFieldLabels: { appointment_date: "Pickup date", appointment_time: "Pickup time" },
        structuredFieldDisplay: { appointment_date: "20 Oct 2026", appointment_time: "05:00 PM IST" },
      },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    const section = await within(dialog).findByTestId("structured-summary");
    expect(within(section).getByText("Pickup date")).toBeInTheDocument();
    expect(within(section).getByText("20 Oct 2026")).toBeInTheDocument();
    const time = within(section).getByText("05:00 PM IST");
    expect(time.closest('[role="cell"]')).toHaveAttribute("title", "17:00");
    expect(within(section).queryByText("2026-10-20")).not.toBeInTheDocument();
    expect(within(section).getByText("not determined")).toBeInTheDocument();
  });

  it("shows a processing state while the analysis is pending", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      summary: { ...SUMMARY, status: "processing", summary: null, callOutcome: null, nextBestAction: null, customerCommitments: [], importantFacts: [], unresolvedItems: [], missingSlots: [] },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/still being generated/)).toBeInTheDocument();
  });

  it("shows the failure state with the deterministic fallback", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({
      ...DETAIL,
      summary: { ...SUMMARY, status: "failed", summary: null, error: "analysis_unavailable" },
    } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    expect(await within(dialog).findByText(/could not be generated/)).toBeInTheDocument();
    expect(within(dialog).getByText(/deterministic fallback/)).toBeInTheDocument();
  });

  it("renders nothing when no analysis exists for the call", async () => {
    vi.mocked(api.getConversation).mockResolvedValue({ ...DETAIL, summary: null } as never);
    const user = userEvent.setup();
    const dialog = await openDrawer(user);
    await within(dialog).findByText(/Namaste, this is Billing Bot/);
    expect(within(dialog).queryByText("AI call summary")).not.toBeInTheDocument();
  });
});
