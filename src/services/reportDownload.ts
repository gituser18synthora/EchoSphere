import { downloadFile } from "@/services/fileDownload";

export { filenameFromDisposition } from "@/services/fileDownload";

export type ReportType = "usage" | "revenue" | "ai_cost";
export type ReportExportFormat = "csv" | "xlsx";

export type ReportExportFilters = {
  tenantId?: string;
  botId?: string;
} & (
  | { days: number }
  /** Exact days (`YYYY-MM-DD`), both inclusive. */
  | { dateFrom: string; dateTo: string }
);

function fallbackFilename(reportType: ReportType, format: ReportExportFormat): string {
  return `echosphere-${reportType.replace(/_/g, "-")}.${format}`;
}

export async function downloadReport(
  reportType: ReportType,
  format: ReportExportFormat,
  filters: ReportExportFilters,
): Promise<string> {
  const params = new URLSearchParams({ format });
  if ("days" in filters) {
    params.set("days", String(filters.days));
  } else {
    params.set("dateFrom", filters.dateFrom);
    params.set("dateTo", filters.dateTo);
  }
  if (filters.tenantId) params.set("tenantId", filters.tenantId);
  if (filters.botId) params.set("botId", filters.botId);

  const expected = format === "csv"
    ? "text/csv"
    : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  return downloadFile({
    url: `/api/v1/reports/${encodeURIComponent(reportType)}/export?${params.toString()}`,
    fallbackFilename: fallbackFilename(reportType, format),
    accept: expected,
    expectedContentTypes: [expected],
  });
}
