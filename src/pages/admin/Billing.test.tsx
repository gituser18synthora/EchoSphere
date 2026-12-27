import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Billing from "@/pages/admin/Billing";
import * as api from "@/services/api";
import * as exportApi from "@/services/exportDownload";

vi.mock("@/services/api", () => ({
  listInvoices: vi.fn(),
  getBillingSummary: vi.fn(),
}));
vi.mock("@/services/exportDownload", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/services/exportDownload")>();
  return {
    ...actual,
    downloadOperationalExport: vi.fn(),
    downloadInvoicePdf: vi.fn(),
  };
});
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({ toast: vi.fn() }),
}));

const INVOICES = [
  {
    id: "inv-001",
    tenantId: "tn-001",
    tenant: "Acme Health",
    period: "Jul 2026",
    amount: 500,
    status: "paid",
    issuedAt: "2026-07-01",
  },
  {
    id: "inv-002",
    tenantId: "tn-002",
    tenant: "Northwind",
    period: "Jul 2026",
    amount: 300,
    status: "open",
    issuedAt: "2026-07-02",
  },
] as const;

const SUMMARY = {
  period: { from: "2026-12-01", to: "2026-12-27" },
  mrrUsd: 12290.5,
  activeSubscriptions: 2,
  invoices: {
    paid: { count: 1, amountUsd: 500 }, open: { count: 1, amountUsd: 300 },
    past_due: { count: 0, amountUsd: 0 }, void: { count: 0, amountUsd: 0 },
  },
  tenants: [
    { tenantId: "tn-003", tenant: "Pristine", plan: null, subscriptionStatus: null, mrrUsd: 0,
      minutesIncluded: null, calls: 83847, minutes: 22398.62, costUsd: 321.076 },
    { tenantId: "tn-002", tenant: "Quill", plan: "Growth", subscriptionStatus: "past_due", mrrUsd: 2400,
      minutesIncluded: 80000, calls: 0, minutes: 0, costUsd: 0 },
  ],
  costUsd: 321.076,
};

describe("Super Admin Billing", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listInvoices).mockResolvedValue(INVOICES as never);
    vi.mocked(api.getBillingSummary).mockResolvedValue(SUMMARY as never);
    vi.mocked(exportApi.downloadOperationalExport).mockResolvedValue("invoices.csv");
    vi.mocked(exportApi.downloadInvoicePdf).mockResolvedValue("inv-001.pdf");
  });

  it("exports all filtered invoices as CSV or Excel and downloads real PDFs", async () => {
    const user = userEvent.setup();
    render(<Billing />);
    await screen.findByText("Acme Health");

    await user.type(screen.getByLabelText("Search invoices"), "Acme");
    await user.selectOptions(
      screen.getByLabelText("Filter invoices by status"),
      "paid",
    );
    expect(screen.queryByText("Northwind")).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Export format"), "xlsx");
    await user.click(screen.getByRole("button", { name: "Export" }));
    expect(exportApi.downloadOperationalExport).toHaveBeenCalledWith(
      "invoices",
      "xlsx",
      { search: "Acme", status: "paid" },
    );

    await user.click(screen.getByRole("button", { name: "PDF" }));
    expect(exportApi.downloadInvoicePdf).toHaveBeenCalledWith("inv-001");
  });

  it("shows exact amounts and this month's usage, with or without a plan", async () => {
    render(<Billing />);
    expect(await screen.findByText("$12,290.50")).toBeInTheDocument();          // not "$12K"
    const withoutPlan = screen.getByText("Pristine").closest("tr")!;
    expect(withoutPlan).toHaveTextContent("No plan");
    expect(withoutPlan).toHaveTextContent("83,847");
    expect(withoutPlan).toHaveTextContent("$321.08");
    expect(screen.getByText("Quill").closest("tr")!).toHaveTextContent("0 / 80,000");
  });

  it("does not show zeros when the figures could not be loaded", async () => {
    vi.mocked(api.getBillingSummary).mockRejectedValue(new Error("Service unavailable"));
    render(<Billing />);
    expect(await screen.findByText("Service unavailable")).toBeInTheDocument();
    expect(screen.queryByText("MRR")).not.toBeInTheDocument();
    expect(await screen.findByText("Acme Health")).toBeInTheDocument();         // the invoices still work
  });

  it("offers no reminder: nothing sends one", async () => {
    vi.mocked(api.listInvoices).mockResolvedValue([{ ...INVOICES[1], status: "past_due" }] as never);
    render(<Billing />);
    await screen.findByText("Northwind");
    expect(screen.queryByRole("button", { name: /reminder/i })).not.toBeInTheDocument();
  });

  it("says that there are no invoices yet", async () => {
    vi.mocked(api.listInvoices).mockResolvedValue([]);
    render(<Billing />);
    expect(await screen.findByText("No invoices yet")).toBeInTheDocument();
  });
});
