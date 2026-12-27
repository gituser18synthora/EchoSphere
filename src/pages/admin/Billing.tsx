import { useMemo, useState } from "react";
import { useAsync } from "@/hooks/useAsync";
import { getBillingSummary, listInvoices } from "@/services/api";
import { DataTable } from "@/components/DataTable";
import { Button, CardSkeleton, ErrorState, KpiCard, StatusChip } from "@/components/ui";
import { ExportControls } from "@/components/ExportControls";
import { useApp } from "@/state/AppContext";
import {
  downloadInvoicePdf,
  downloadOperationalExport,
} from "@/services/exportDownload";
import { formatIstDate } from "@/services/istTime";
import { formatMoney } from "@/services/money";

const usd = (amount: number) => formatMoney(amount, "USD");

export default function Billing() {
  const q = useAsync(listInvoices, []);
  const summaryQ = useAsync(getBillingSummary, []);
  const summary = summaryQ.data;
  const { toast } = useApp();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [pdfBusy, setPdfBusy] = useState<Set<string>>(() => new Set());

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (q.data ?? []).filter((invoice) => (
      (!needle
        || invoice.id.toLowerCase().includes(needle)
        || invoice.tenant.toLowerCase().includes(needle)
        || invoice.period.toLowerCase().includes(needle))
      && (!status || invoice.status === status)
    ));
  }, [q.data, search, status]);

  const startPdfDownload = async (invoiceId: string) => {
    if (pdfBusy.has(invoiceId)) return;
    setPdfBusy((current) => new Set(current).add(invoiceId));
    try {
      const filename = await downloadInvoicePdf(invoiceId);
      toast(`Downloaded ${filename}`);
    } catch (error) {
      toast(error instanceof Error ? error.message : "Invoice download failed.", "error");
    } finally {
      setPdfBusy((current) => {
        const next = new Set(current);
        next.delete(invoiceId);
        return next;
      });
    }
  };

  return (
    <>
      <div className="page-head">
        <div className="page-head-titles">
          <h1 className="page-title">Billing</h1>
          <p className="page-sub">Recurring revenue, usage cost and invoices across all tenants</p>
        </div>
        <div className="page-actions">
          <ExportControls
            buttonLabel="Export"
            onDownload={(format) => downloadOperationalExport(
              "invoices",
              format,
              {
                search: search.trim() || undefined,
                status: status || undefined,
              },
            )}
          />
        </div>
      </div>

      <div className="grid grid-4">
        {summary ? (
          <>
            <KpiCard label="MRR" value={usd(summary.mrrUsd)} icon="dollar" />
            <KpiCard label="Collected" value={usd(summary.invoices.paid.amountUsd)} icon="check-circle" />
            <KpiCard label="Outstanding" value={usd(summary.invoices.open.amountUsd)} icon="clock" />
            <KpiCard label="Past due" value={usd(summary.invoices.past_due.amountUsd)} icon="alert" />
          </>
        ) : summaryQ.loading ? Array.from({ length: 4 }).map((_, i) => <CardSkeleton key={i} rows={1} />) : null}
      </div>
      {summaryQ.error && <ErrorState message={summaryQ.error} onRetry={summaryQ.reload} />}

      {!summaryQ.error && (
        <div className="card mt-16">
          <div className="card-header">
            <div>
              <span className="card-title">Usage this month</span>
              <div className="t-micro">
                {summary
                  ? `${formatIstDate(summary.period.from)} – ${formatIstDate(summary.period.to)} · provider cost ${usd(summary.costUsd)}`
                  : "Calls, minutes and provider cost per tenant"}
              </div>
            </div>
          </div>
          <DataTable
            loading={summaryQ.loading} rows={summary?.tenants ?? null} rowKey={(t) => t.tenantId}
            empty={{ icon: "dollar", title: "No usage this month" }}
            columns={[
              { key: "tenant", header: "Tenant", sortValue: (t) => t.tenant, render: (t) => <span className="t-strong">{t.tenant}</span> },
              { key: "plan", header: "Plan", sortValue: (t) => t.plan ?? "", render: (t) => t.plan
                ? <span className="row gap-4"><span className="tag">{t.plan}</span>{t.subscriptionStatus !== "active" && <StatusChip status={t.subscriptionStatus ?? ""} />}</span>
                : <span className="t-sub">No plan</span> },
              { key: "mrr", header: "MRR", align: "right", sortValue: (t) => t.mrrUsd, render: (t) => <span className="t-num">{t.plan ? usd(t.mrrUsd) : "—"}</span> },
              { key: "calls", header: "Calls", align: "right", sortValue: (t) => t.calls, render: (t) => <span className="t-num">{t.calls.toLocaleString()}</span> },
              {
                key: "minutes", header: "Minutes", align: "right", sortValue: (t) => t.minutes,
                render: (t) => (
                  <span className="t-num">
                    {Math.round(t.minutes).toLocaleString()}{t.minutesIncluded ? ` / ${t.minutesIncluded.toLocaleString()}` : ""}
                  </span>
                ),
              },
              { key: "cost", header: "Provider cost", align: "right", sortValue: (t) => t.costUsd, render: (t) => <span className="t-num">{usd(t.costUsd)}</span> },
            ]}
          />
        </div>
      )}

      <h2 className="card-title mt-16">Invoices</h2>
      <div className="filter-bar">
        <div className="search-box">
          <input
            className="input"
            aria-label="Search invoices"
            placeholder="Search invoice, tenant or period…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <select
          className="select"
          aria-label="Filter invoices by status"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="">All statuses</option>
          <option value="paid">Paid</option>
          <option value="open">Open</option>
          <option value="past_due">Past due</option>
          <option value="void">Void</option>
        </select>
      </div>

      <div className="card mt-16">
        <DataTable
          loading={q.loading} error={q.error} onRetry={q.reload} rows={rows}
          empty={{
            icon: "card", title: search || status ? "No matching invoices" : "No invoices yet",
            body: search || status ? undefined : "No invoice has been recorded for any tenant.",
          }}
          columns={[
            { key: "id", header: "Invoice", sortValue: (i) => i.id, render: (i) => <code style={{ fontSize: 12 }}>{i.id}</code> },
            { key: "tenant", header: "Tenant", sortValue: (i) => i.tenant, render: (i) => <span className="t-strong">{i.tenant}</span> },
            { key: "period", header: "Period" },
            { key: "amount", header: "Amount", align: "right", sortValue: (i) => i.amount, render: (i) => <span className="t-num">{usd(i.amount)}</span> },
            { key: "status", header: "Status", sortValue: (i) => i.status, render: (i) => <StatusChip status={i.status} /> },
            { key: "issued", header: "Issued", render: (i) => <span className="t-sub">{formatIstDate(i.issuedAt)}</span> },
            {
              key: "act", header: "", width: 120,
              render: (i) => (
                <div className="row gap-4">
                  <Button
                    size="sm"
                    variant="ghost"
                    icon="download"
                    busy={pdfBusy.has(i.id)}
                    onClick={() => void startPdfDownload(i.id)}
                  >
                    PDF
                  </Button>
                </div>
              ),
            },
          ]}
        />
      </div>
    </>
  );
}
