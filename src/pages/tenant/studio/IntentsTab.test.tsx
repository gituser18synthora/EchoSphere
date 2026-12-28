import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import IntentsTab from "@/pages/tenant/studio/IntentsTab";
import * as api from "@/services/api";
import type { Intent, VoiceBot } from "@/types/domain";

vi.mock("@/services/api", () => ({
  createEntity: vi.fn(),
  createIntent: vi.fn(),
  deleteEntity: vi.fn(),
  deleteIntent: vi.fn(),
  downloadIntentImportTemplateCsv: vi.fn(),
  downloadIntentsCsv: vi.fn(),
  duplicateEntity: vi.fn(),
  duplicateIntent: vi.fn(),
  exportIntentsPackage: vi.fn(),
  getIntentImportTemplate: vi.fn(),
  importIntents: vi.fn(),
  listApis: vi.fn(),
  listEntities: vi.fn(),
  listIntents: vi.fn(),
  listLanguages: vi.fn(),
  listWorkflows: vi.fn(),
  previewIntentImport: vi.fn(),
  testEntity: vi.fn(),
  testIntents: vi.fn(),
  updateEntity: vi.fn(),
  updateIntent: vi.fn(),
}));

const toast = vi.fn();
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({ toast, hasPermission: () => true }),
}));

const BOT = { id: "bot_1", name: "Jeeves", languages: ["hi-IN", "en-IN", "ta-IN"] } as VoiceBot;

const intent = (extra: Partial<Intent>): Intent => ({
  id: "in_1", botId: BOT.id, name: "address_rejected", code: "address_rejected", category: "",
  description: "Caller rejects the address", samples: [], languages: [], confidenceThreshold: 0.7,
  avgConfidence30d: 0.8, route: "workflow:wf_1", entities: [], optionalEntities: [],
  workflowId: null, apiConnectionId: null, kbIds: [], priority: 100, fallbackBehavior: "clarify",
  handoffEnabled: false, status: "active", version: 3, testPass: 0, testTotal: 0,
  ...extra,
});

const MULTI = intent({
  samples: ["नहीं, यह पता गलत है", "no that is wrong", "galat hai"],
  samplesByLanguage: { "hi-IN": ["नहीं, यह पता गलत है"], "en-IN": ["no that is wrong"], und: ["galat hai"] },
  languages: ["hi-IN", "en-IN"],
});
const LEGACY = intent({
  id: "in_2", name: "greeting", code: "greeting", samples: ["hello", "namaste"],
  samplesByLanguage: { und: ["hello", "namaste"] }, route: "",
});
const ANSWER = intent({
  id: "in_3", name: "address_confirmed", code: "address_confirmed", route: "answer",
  samples: ["haan"], samplesByLanguage: { "hi-IN": ["haan"] },
});

async function openIntent(name: string) {
  const user = userEvent.setup();
  render(<IntentsTab bot={BOT} />);
  await user.click(await screen.findByText(name));
  const drawer = await screen.findByRole("dialog");
  return { user, drawer: within(drawer) };
}

describe("IntentsTab multilingual intents", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listIntents).mockResolvedValue([MULTI, LEGACY, ANSWER]);
    vi.mocked(api.listEntities).mockResolvedValue([]);
    vi.mocked(api.listWorkflows).mockResolvedValue([]);
    vi.mocked(api.listApis).mockResolvedValue([]);
    vi.mocked(api.listLanguages).mockResolvedValue([
      { code: "hi-IN", name: "Hindi" }, { code: "en-IN", name: "English (India)" },
      { code: "ta-IN", name: "Tamil" }, { code: "te-IN", name: "Telugu" },
    ] as Awaited<ReturnType<typeof api.listLanguages>>);
    vi.mocked(api.updateIntent).mockResolvedValue(MULTI);
    vi.mocked(api.createIntent).mockResolvedValue(MULTI);
  });

  it("lists the phrase total with the languages covered, and marks workflow answers", async () => {
    render(<IntentsTab bot={BOT} />);
    await screen.findByText("address_rejected");
    expect(screen.getByText("3 · 2 languages")).toBeInTheDocument();
    expect(screen.getByText("1 · 1 language")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("Workflow answer")).toBeInTheDocument();
  });

  it("groups phrases per bot language, with counts and an unassigned group", async () => {
    const { drawer } = await openIntent("address_rejected");
    expect(drawer.getByText("Training phrases (3)")).toBeInTheDocument();
    const tabs = drawer.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Hindi (hi-IN) · 1", "English (India) (en-IN) · 1", "Tamil (ta-IN) · 0", "Unassigned · 1"]);
    expect(drawer.getByRole("tab", { name: "Hindi (hi-IN) · 1" })).toHaveAttribute("aria-selected", "true");
    expect(drawer.getByText("“नहीं, यह पता गलत है”")).toBeInTheDocument();
    expect(drawer.queryByText("“no that is wrong”")).not.toBeInTheDocument();
  });

  it("adds, removes and moves phrases and saves them by language without touching the route", async () => {
    const { user, drawer } = await openIntent("address_rejected");

    await user.click(drawer.getByRole("tab", { name: "Tamil (ta-IN) · 0" }));
    await user.type(drawer.getByLabelText("Add training phrase"), "இல்லை, இந்த முகவரி தவறு{Enter}");
    expect(drawer.getByRole("tab", { name: "Tamil (ta-IN) · 1" })).toBeInTheDocument();

    await user.type(drawer.getByLabelText("Add training phrase"), "No  that is WRONG{Enter}");
    expect(drawer.getByText("That training phrase is already listed under English (India) (en-IN).")).toBeInTheDocument();
    await user.clear(drawer.getByLabelText("Add training phrase"));

    await user.click(drawer.getByRole("tab", { name: "Unassigned · 1" }));
    await user.selectOptions(drawer.getByLabelText("Move galat hai to"), "hi-IN");
    expect(drawer.getByRole("tab", { name: "Hindi (hi-IN) · 2" })).toBeInTheDocument();

    await user.click(drawer.getByRole("tab", { name: "English (India) (en-IN) · 1" }));
    await user.click(drawer.getByLabelText("Remove sample no that is wrong"));
    expect(drawer.getByText("Training phrases (3)")).toBeInTheDocument();

    await user.click(drawer.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIntent).toHaveBeenCalledTimes(1));
    const [id, body] = vi.mocked(api.updateIntent).mock.calls[0];
    expect(id).toBe("in_1");
    expect(body.samplesByLanguage).toEqual({
      "hi-IN": ["नहीं, यह पता गलत है", "galat hai"],
      "ta-IN": ["இல்லை, இந்த முகவரி தவறு"],
    });
    expect(body.languages).toEqual(["hi-IN", "en-IN", "ta-IN"]);
    expect(body).not.toHaveProperty("samples");
    expect(body).not.toHaveProperty("route");
  });

  it("moves all unassigned phrases of an older intent to one language", async () => {
    const { user, drawer } = await openIntent("greeting");
    expect(drawer.getByRole("tab", { name: "Unassigned · 2" })).toHaveAttribute("aria-selected", "true");
    await user.selectOptions(drawer.getByLabelText("Move all unassigned phrases to"), "en-IN");
    await user.click(drawer.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIntent).toHaveBeenCalledTimes(1));
    const body = vi.mocked(api.updateIntent).mock.calls[0][1];
    expect(body.samplesByLanguage).toEqual({ "en-IN": ["hello", "namaste"] });
    expect(body.languages).toEqual(["en-IN"]);
  });

  it("turns an intent into a workflow answer and back", async () => {
    const first = await openIntent("address_rejected");
    const use = within(first.drawer.getByRole("group", { name: "Use" }));
    expect(use.getByRole("button", { name: "Routes the call" })).toHaveAttribute("aria-pressed", "true");
    await first.user.click(use.getByRole("button", { name: "Workflow answer (referenced by workflow branches)" }));
    await first.user.click(first.drawer.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIntent).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateIntent).mock.calls[0][1].route).toBe("answer");
  });

  it("clears the answer route when a workflow answer routes the call again", async () => {
    const { user, drawer } = await openIntent("address_confirmed");
    const use = within(drawer.getByRole("group", { name: "Use" }));
    expect(use.getByRole("button", { name: /Workflow answer/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(use.getByRole("button", { name: "Routes the call" }));
    await user.click(drawer.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIntent).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateIntent).mock.calls[0][1].route).toBe("");
  });

  it("creates an intent with phrases in the language tab that was used", async () => {
    const user = userEvent.setup();
    render(<IntentsTab bot={BOT} />);
    await screen.findByText("address_rejected");
    await user.click(screen.getByRole("button", { name: "New intent" }));
    const drawer = within(await screen.findByRole("dialog"));
    await user.type(drawer.getByPlaceholderText("e.g. Book appointment"), "Wants callback");
    await user.type(drawer.getByLabelText("Add training phrase"), "बाद में call करना{Enter}");
    await user.click(drawer.getByRole("button", { name: "Create intent" }));
    await waitFor(() => expect(api.createIntent).toHaveBeenCalledTimes(1));
    const [botId, body] = vi.mocked(api.createIntent).mock.calls[0];
    expect(botId).toBe(BOT.id);
    expect(body.samplesByLanguage).toEqual({ "hi-IN": ["बाद में call करना"] });
    expect(body.languages).toEqual(["hi-IN"]);
    expect(body).not.toHaveProperty("route");
  });
});

describe("IntentsTab export", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listIntents).mockResolvedValue([MULTI, LEGACY, ANSWER]);
    vi.mocked(api.listEntities).mockResolvedValue([]);
    vi.mocked(api.listWorkflows).mockResolvedValue([]);
    vi.mocked(api.listApis).mockResolvedValue([]);
    vi.mocked(api.listLanguages).mockResolvedValue([]);
    vi.mocked(api.downloadIntentsCsv).mockResolvedValue("intents_bot_1.csv");
    vi.mocked(api.exportIntentsPackage).mockResolvedValue({
      format: "echosphere.intents", version: 1, exportedAt: "2026-12-28T00:00:00Z",
      bot: { id: BOT.id, name: BOT.name }, intents: [],
    });
    URL.createObjectURL = vi.fn(() => "blob:intents");
    URL.revokeObjectURL = vi.fn();
    HTMLAnchorElement.prototype.click = vi.fn();
  });

  it("exports every intent as JSON when nothing is selected", async () => {
    const user = userEvent.setup();
    render(<IntentsTab bot={BOT} />);
    await screen.findByText("address_rejected");
    await user.click(screen.getByRole("button", { name: "Export intents" }));
    await user.click(screen.getByRole("menuitem", { name: "Export as JSON" }));
    await waitFor(() => expect(api.exportIntentsPackage).toHaveBeenCalledWith(BOT.id, undefined));
    expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Exported 3 intents to intents_bot_1.json"));
  });

  it("exports only the selected rows, without opening the row", async () => {
    const user = userEvent.setup();
    render(<IntentsTab bot={BOT} />);
    await screen.findByText("address_rejected");
    await user.click(screen.getByLabelText("Select greeting"));
    await user.click(screen.getByLabelText("Select address_confirmed"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export intents" })).toHaveTextContent("Export selected (2)");
    await user.click(screen.getByRole("button", { name: "Export intents" }));
    await user.click(screen.getByRole("menuitem", { name: "Export as CSV" }));
    await waitFor(() => expect(api.downloadIntentsCsv).toHaveBeenCalledWith(BOT.id, ["in_2", "in_3"]));
    await user.click(screen.getByRole("button", { name: "Clear selection (2)" }));
    expect(screen.getByRole("button", { name: "Export intents" })).toHaveTextContent("Export");
  });

  it("shows why an export failed", async () => {
    vi.mocked(api.downloadIntentsCsv).mockRejectedValue(new Error("Download failed (HTTP 500)."));
    const user = userEvent.setup();
    render(<IntentsTab bot={BOT} />);
    await screen.findByText("address_rejected");
    await user.click(screen.getByRole("button", { name: "Export intents" }));
    await user.click(screen.getByRole("menuitem", { name: "Export as CSV" }));
    expect(await screen.findByText("Download failed (HTTP 500).")).toBeInTheDocument();
  });
});
