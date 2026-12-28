import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { IntentImportDialog } from "@/pages/tenant/studio/IntentImportDialog";
import * as api from "@/services/api";
import type { IntentImportPreview, IntentImportPreviewItem, IntentImportResult } from "@/types/domain";

vi.mock("@/services/api", () => ({
  downloadIntentImportTemplateCsv: vi.fn(),
  downloadIntentsCsv: vi.fn(),
  exportIntentsPackage: vi.fn(),
  getIntentImportTemplate: vi.fn(),
  importIntents: vi.fn(),
  previewIntentImport: vi.fn(),
}));

const item = (extra: Partial<IntentImportPreviewItem>): IntentImportPreviewItem => ({
  index: 1, line: null, code: "address_rejected", name: "Address rejected", action: "create",
  reason: "", existing: null, restoresArchived: false, phraseCount: 3,
  phrasesByLanguage: { "hi-IN": 2, "ta-IN": 1 }, intent: {}, errors: [], warnings: [],
  ...extra,
});

const SKIP_PREVIEW: IntentImportPreview = {
  format: "json", duplicates: "skip",
  totals: { intents: 3, phrases: 5, create: 1, update: 0, skip: 1, error: 1, warnings: 0 },
  fileWarnings: [],
  items: [
    item({}),
    item({ index: 2, code: "greeting", name: "Greeting", action: "skip", phraseCount: 2,
           phrasesByLanguage: { und: 2 }, reason: "An intent with this code already exists on this bot.",
           existing: { id: "in_2", name: "Greeting", code: "greeting" } }),
    item({ index: 3, code: "refund", name: "Refund", action: "error", phraseCount: 0, phrasesByLanguage: {},
           errors: [{ field: "workflow", message: "Workflow 'Refund journey' was not found in this workspace." }] }),
  ],
};

const UPDATE_PREVIEW: IntentImportPreview = {
  ...SKIP_PREVIEW, duplicates: "update",
  totals: { ...SKIP_PREVIEW.totals, update: 1, skip: 0, warnings: 1 },
  items: [
    SKIP_PREVIEW.items[0],
    { ...SKIP_PREVIEW.items[1], action: "update", reason: "",
      warnings: [{ field: "samplesByLanguage", message: "4 existing training phrase(s) are not in the file and will be removed." }] },
    SKIP_PREVIEW.items[2],
  ],
};

const RESULT: IntentImportResult = {
  format: "json", duplicates: "update",
  totals: { created: 1, updated: 1, skipped: 0, failed: 1 },
  created: [{ index: 1, line: null, code: "address_rejected", name: "Address rejected", id: "in_9", warnings: [] }],
  updated: [{ index: 2, line: null, code: "greeting", name: "Greeting", id: "in_2", warnings: [] }],
  skipped: [],
  failed: [{ index: 3, line: null, code: "refund", name: "Refund", warnings: [],
             errors: [{ field: "workflow", message: "Workflow 'Refund journey' was not found in this workspace." }],
             reason: "Workflow 'Refund journey' was not found in this workspace." }],
  fileWarnings: [],
};

const CONTENT = JSON.stringify({ format: "echosphere.intents", version: 1, intents: [] });
const jsonFile = () => new File([CONTENT], "intents_bot_1.json", { type: "application/json" });

function renderDialog(props: Partial<Parameters<typeof IntentImportDialog>[0]> = {}) {
  const onImported = vi.fn();
  const onClose = vi.fn();
  render(
    <IntentImportDialog botId="bot_1" open canManage onClose={onClose} onImported={onImported} {...props} />,
  );
  return { onImported, onClose, dialog: within(screen.getByRole("dialog", { name: "Import intents" })) };
}

describe("IntentImportDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.previewIntentImport).mockImplementation(async (_botId, body) =>
      (body.duplicates === "update" ? UPDATE_PREVIEW : SKIP_PREVIEW));
    vi.mocked(api.importIntents).mockResolvedValue(RESULT);
    vi.mocked(api.downloadIntentImportTemplateCsv).mockResolvedValue("intents_import_template.csv");
  });

  it("previews the file, switches to update, imports and shows the summary", async () => {
    const user = userEvent.setup();
    const { dialog, onImported } = renderDialog();
    expect(dialog.getByRole("button", { name: "Import" })).toBeDisabled();

    await user.upload(dialog.getByLabelText("Choose intents file"), jsonFile());
    await waitFor(() => expect(api.previewIntentImport).toHaveBeenCalledWith(
      "bot_1", { format: "json", content: CONTENT, duplicates: "skip" }));

    const rows = within(await dialog.findByRole("table", { name: "Import preview" })).getAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(within(rows[1]).getByText("Create")).toBeInTheDocument();
    expect(within(rows[1]).getByText("hi-IN 2 · ta-IN 1")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Skip")).toBeInTheDocument();
    expect(within(rows[2]).getByText("unassigned 2")).toBeInTheDocument();
    expect(within(rows[2]).getByText("An intent with this code already exists on this bot.")).toBeInTheDocument();
    expect(within(rows[3]).getByText("Error")).toBeInTheDocument();
    expect(within(rows[3]).getByText("Workflow 'Refund journey' was not found in this workspace.")).toBeInTheDocument();
    const totals = dialog.getByLabelText("Preview totals");
    expect(totals).toHaveTextContent("1 to create");
    expect(totals).toHaveTextContent("1 to skip");
    expect(totals).toHaveTextContent("1 with errors");
    expect(dialog.getByRole("button", { name: "Import 1 intent" })).toBeEnabled();

    const choice = within(dialog.getByRole("group", { name: "When an intent already exists" }));
    expect(choice.getByRole("button", { name: "Skip" })).toHaveAttribute("aria-pressed", "true");
    await user.click(choice.getByRole("button", { name: "Update" }));
    await waitFor(() => expect(api.previewIntentImport).toHaveBeenLastCalledWith(
      "bot_1", { format: "json", content: CONTENT, duplicates: "update" }));
    expect(await dialog.findByText("4 existing training phrase(s) are not in the file and will be removed.")).toBeInTheDocument();
    expect(dialog.getByLabelText("Preview totals")).toHaveTextContent("1 to update");

    await user.click(dialog.getByRole("button", { name: "Import 2 intents" }));
    await waitFor(() => expect(api.importIntents).toHaveBeenCalledWith(
      "bot_1", { format: "json", content: CONTENT, duplicates: "update" }));

    expect(await dialog.findByText("Import finished")).toBeInTheDocument();
    expect(dialog.getByLabelText("Import result")).toHaveTextContent("1 created · 1 updated · 0 skipped · 1 failed");
    expect(dialog.getByText(/Workflow 'Refund journey' was not found/)).toBeInTheDocument();
    expect(onImported).toHaveBeenCalledWith(RESULT);
    expect(dialog.getByRole("button", { name: "Done" })).toBeInTheDocument();
  });

  it("sends a CSV file as csv", async () => {
    const user = userEvent.setup();
    const { dialog } = renderDialog();
    const csv = "\ufeffcode,name,language,sample\naddress_rejected,Address rejected,ta-IN,இல்லை\n";
    await user.upload(dialog.getByLabelText("Choose intents file"), new File([csv], "phrases.csv", { type: "text/csv" }));
    await waitFor(() => expect(api.previewIntentImport).toHaveBeenCalledTimes(1));
    const body = vi.mocked(api.previewIntentImport).mock.calls[0][1];
    expect(body.format).toBe("csv");
    expect(body.content).toContain("இல்லை");
  });

  it("shows the server's reason for an unreadable file and keeps Import disabled", async () => {
    vi.mocked(api.previewIntentImport).mockRejectedValue(
      new Error("This file is not valid JSON. Select an intents JSON export, or start from the template."));
    const user = userEvent.setup();
    const { dialog } = renderDialog();
    await user.upload(dialog.getByLabelText("Choose intents file"), new File(["{oops"], "broken.json", { type: "application/json" }));
    expect(await dialog.findByText("This file cannot be imported")).toBeInTheDocument();
    expect(dialog.getByText(/This file is not valid JSON/)).toBeInTheDocument();
    expect(dialog.queryByRole("table")).not.toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Import" })).toBeDisabled();
    expect(api.importIntents).not.toHaveBeenCalled();
  });

  it("refuses a file over 2 MB without sending it", async () => {
    const user = userEvent.setup();
    const { dialog } = renderDialog();
    const big = new File([new Uint8Array(2 * 1024 * 1024 + 1)], "huge.csv", { type: "text/csv" });
    await user.upload(dialog.getByLabelText("Choose intents file"), big);
    expect(await dialog.findByText(/“huge.csv” is larger than 2 MB/)).toBeInTheDocument();
    expect(api.previewIntentImport).not.toHaveBeenCalled();
  });

  it("keeps Import disabled when nothing would be written, and without permission", async () => {
    vi.mocked(api.previewIntentImport).mockResolvedValue({
      ...SKIP_PREVIEW, totals: { ...SKIP_PREVIEW.totals, create: 0 }, items: SKIP_PREVIEW.items.slice(1),
    });
    const user = userEvent.setup();
    const first = renderDialog();
    await user.upload(first.dialog.getByLabelText("Choose intents file"), jsonFile());
    expect(await first.dialog.findByText("Nothing to write: every intent is skipped or has errors.")).toBeInTheDocument();
    expect(first.dialog.getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("respects the permission gate", async () => {
    const user = userEvent.setup();
    const { dialog } = renderDialog({ canManage: false, permTitle: "Requires the manage_intents permission" });
    await user.upload(dialog.getByLabelText("Choose intents file"), jsonFile());
    const button = await dialog.findByRole("button", { name: "Import 1 intent" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Requires the manage_intents permission");
  });

  it("downloads the templates", async () => {
    const user = userEvent.setup();
    const { dialog } = renderDialog();
    await user.click(dialog.getByRole("button", { name: "CSV template" }));
    await waitFor(() => expect(api.downloadIntentImportTemplateCsv).toHaveBeenCalledWith("bot_1"));
    vi.mocked(api.getIntentImportTemplate).mockRejectedValue(new Error("Request failed (HTTP 500)."));
    await user.click(dialog.getByRole("button", { name: "JSON template" }));
    expect(await dialog.findByText("Request failed (HTTP 500).")).toBeInTheDocument();
  });
});
