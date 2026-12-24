/* Voice Settings inside the Voice Preview modal.

   The settings shown are driven entirely by the selected provider/model's
   catalog paramsSchema, so these tests pin the behaviour that depends on it:
   - only the selected model's settings render (Sarvam v2 pitch vs v3
     temperature, loudness with each model's range; ElevenLabs
     speed/speaker-boost vs Eleven v3)
   - switching model drops unsupported settings, clamps carried ones into the
     new range and reveals the new model's controls
   - Preview synthesizes the unsaved draft
   - applying stages the draft, and only an explicit Save persists it
   - reset restores schema defaults */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import VoiceTab from "@/pages/tenant/studio/VoiceTab";
import type { VoiceBot } from "@/types/domain";
import * as api from "@/services/api";

vi.mock("@/services/api", () => ({
  getVoiceSettings: vi.fn(),
  getProviderCatalog: vi.fn(),
  listLanguages: vi.fn(),
  listProviderModels: vi.fn(),
  listProviderVoices: vi.fn(),
  getModelLanguages: vi.fn(),
  getRuntimeContext: vi.fn(),
  saveVoiceSettings: vi.fn(),
  validateVoiceConfig: vi.fn(),
  testProviderConnection: vi.fn(),
  generateTtsPreview: vi.fn(),
  listPrompts: vi.fn(),
  listPronunciationDictionaries: vi.fn(),
  getPronunciationDictionary: vi.fn(),
  createPronunciationDictionary: vi.fn(),
  updatePronunciationDictionary: vi.fn(),
  deletePronunciationDictionary: vi.fn(),
}));
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({ toast: vi.fn(), hasPermission: () => true }),
}));

const BOT = { id: "bot_1", languages: ["en-IN", "hi-IN"] } as unknown as VoiceBot;

/* Mirrors the seeded catalog: v2 documents pitch and wider pace/loudness
   ranges, v3 documents temperature instead and loudness 0.1–2.5; eleven_v3
   has no speed control. */
/* min_buffer_size mirrors the corrected catalog: Sarvam documents 30–200
   (default 50) for WebSocket streaming. dict_id is a widget-backed entry —
   rendered as the dictionary selector, never a raw text input. */
const SARVAM_MODELS = [
  {
    code: "bulbul:v3", displayName: "Bulbul v3", isDefault: true, capability: "tts",
    streaming: true, speedRange: [0.5, 2] as [number, number],
    paramsSchema: {
      pace: { type: "number", min: 0.5, max: 2, step: 0.05, default: 1, label: "Pace" },
      loudness: { type: "number", min: 0.1, max: 2.5, step: 0.1, default: 1, label: "Loudness" },
      temperature: { type: "number", min: 0.01, max: 1, step: 0.01, default: 0.6, label: "Temperature" },
      min_buffer_size: { type: "integer", min: 30, max: 200, default: 50, label: "Min buffer size" },
      dict_id: {
        type: "string", optional: true, label: "Pronunciation dictionary",
        widget: "dictionary", section: "pronunciation",
      },
      enable_preprocessing: { type: "boolean", default: true, fixed: true, label: "Preprocessing" },
    },
  },
  {
    code: "bulbul:v2", displayName: "Bulbul v2", isDefault: false, capability: "tts",
    streaming: true, speedRange: [0.3, 3] as [number, number],
    paramsSchema: {
      pace: { type: "number", min: 0.3, max: 3, step: 0.05, default: 1, label: "Pace" },
      pitch: { type: "number", min: -0.75, max: 0.75, step: 0.05, default: 0, label: "Pitch" },
      loudness: { type: "number", min: 0.3, max: 3, step: 0.1, default: 1, label: "Loudness" },
      enable_preprocessing: { type: "boolean", default: false, label: "Preprocessing" },
      min_buffer_size: { type: "integer", min: 30, max: 200, default: 50, label: "Min buffer size" },
    },
  },
];

const ELEVEN_MODELS = [
  {
    code: "eleven_flash_v2_5", displayName: "Eleven Flash v2.5", isDefault: true,
    capability: "tts", streaming: true, speedRange: [0.7, 1.2] as [number, number],
    paramsSchema: {
      stability: { type: "number", min: 0, max: 1, step: 0.05, default: 0.5, label: "Stability" },
      similarity_boost: { type: "number", min: 0, max: 1, step: 0.05, default: 0.75, label: "Similarity boost" },
      style: { type: "number", min: 0, max: 1, step: 0.05, default: 0, label: "Style" },
      use_speaker_boost: { type: "boolean", default: true, label: "Speaker boost" },
      speed: { type: "number", min: 0.7, max: 1.2, step: 0.05, default: 1, label: "Speed" },
    },
  },
  {
    code: "eleven_v3", displayName: "Eleven v3 (expressive)", isDefault: false,
    capability: "tts", streaming: false, speedRange: null,
    paramsSchema: {
      stability: {
        type: "enum", values: [0, 0.5, 1], default: 0.5, label: "Stability",
        labels: { "0": "Creative", "0.5": "Natural", "1": "Robust" },
      },
      similarity_boost: { type: "number", min: 0, max: 1, step: 0.05, default: 1, label: "Similarity boost" },
    },
  },
];

const voice = (id: string, name: string, modelCodes: string[], provider = "sarvam") => ({
  id, name, gender: "female", provider, providerVoiceId: id.replace("vp-", ""),
  languages: [], modelCodes, locale: null, premium: false,
  isDefault: false, status: "active", providerSettings: {}, sampleText: null,
});

function baseSettings(overrides: Record<string, unknown> = {}) {
  return {
    speed: 1, pauseMs: 350, empathy: 50, energy: 50,
    sttProvider: "", sttModel: "", sttLanguage: "", sttSettings: {},
    llmProvider: "", llmModel: "", llmSettings: {},
    ttsProvider: "sarvam", ttsModel: "bulbul:v3", ttsVoice: "vp-shubh", ttsSettings: {},
    fallbackProvider: "", fallbackModel: "", fallbackVoice: "",
    languageVoiceMap: { default: "en-IN" },
    audioSettings: {
      browser: { codec: "linear16", sampleRate: 16000 },
      telephony: { codec: "mulaw", sampleRate: 8000 },
    },
    ...overrides,
  };
}

function installMocks(settings: Record<string, unknown> = baseSettings()) {
  vi.mocked(api.getVoiceSettings).mockResolvedValue(settings as never);
  vi.mocked(api.getProviderCatalog).mockResolvedValue({
    stt: [], llm: [],
    tts: [
      { code: "sarvam", name: "Sarvam AI", capability: "tts", description: "", requiresApiKey: true, hasCredentials: true },
      { code: "elevenlabs", name: "ElevenLabs", capability: "tts", description: "", requiresApiKey: true, hasCredentials: true },
    ],
  } as never);
  vi.mocked(api.listLanguages).mockResolvedValue([
    { id: "l1", code: "en-IN", name: "English (India)", enabled: true },
    { id: "l2", code: "hi-IN", name: "Hindi", enabled: true },
  ] as never);
  vi.mocked(api.listPrompts).mockResolvedValue([
    {
      id: "prompt_greeting", botId: "bot_1", type: "greeting", name: "Greeting",
      variables: [], state: "draft", activeVersion: 2,
      versions: [
        {
          version: 1, editedBy: "user", editedAt: "", note: "",
          promptMode: "full", variants: [{ language: "en-IN", content: "Old greeting" }],
        },
        {
          version: 2, editedBy: "user", editedAt: "", note: "",
          promptMode: "full", variants: [
            { language: "en-IN", content: "Hello {customer_name} from {lender_name}. I am {voice_speaker_name}." },
            { language: "hi-IN", content: "नमस्कार! मैं {lender_name} की तरफ़ से {voice_speaker_name} बोल रहा हूँ। क्या मेरी बात {customer_name} जी से हो रही है?" },
          ],
        },
      ],
    },
  ] as never);
  vi.mocked(api.getRuntimeContext).mockResolvedValue({
    id: "ctx_1", botId: "bot_1", name: "User details", sourceMode: "manual",
    apiConnectionId: null, responsePath: null, fields: [], allowAdditional: true,
    testPayload: { customer_name: "JP", lender_name: "ईडाएस" },
    missingValuePolicy: null, domainPolicy: "collections", status: "active", configured: true,
  } as never);
  vi.mocked(api.listProviderModels).mockImplementation(((_cap: string, provider: string) =>
    Promise.resolve(provider === "sarvam" ? SARVAM_MODELS
      : provider === "elevenlabs" ? ELEVEN_MODELS : [])) as never);
  vi.mocked(api.listProviderVoices).mockImplementation(((provider: string) =>
    Promise.resolve(provider === "sarvam"
      ? [voice("vp-shubh", "Shubh", ["bulbul:v3", "bulbul:v2"])]
      : provider === "elevenlabs"
        ? [voice("vp-rachel", "Rachel", ["eleven_flash_v2_5", "eleven_v3"], "elevenlabs")]
        : [])) as never);
  vi.mocked(api.getModelLanguages).mockResolvedValue(
    { languages: [], supportsAutoDetect: true, languageAgnostic: true } as never);
  vi.mocked(api.saveVoiceSettings).mockResolvedValue({ settings, warnings: [] } as never);
  vi.mocked(api.generateTtsPreview).mockResolvedValue({
    audioBase64: "AAAA", mimeType: "audio/wav", sampleRate: 16000,
    ttfaMs: 12, totalMs: 40, provider: "sarvam", voice: "vp-shubh",
  } as never);
  vi.mocked(api.listPronunciationDictionaries).mockResolvedValue([
    {
      id: "pd_1", provider: "sarvam", dictId: "p_5cb7faa6", name: "Collections Hindi",
      description: null, languageWordCounts: { "hi-IN": 3 }, createdAt: null, updatedAt: null,
    },
  ] as never);
}

/** Open the preview modal from the Text-to-Speech card. */
async function openPreview(user: ReturnType<typeof userEvent.setup>) {
  render(<VoiceTab bot={BOT} />);
  await screen.findByText("Hindi");
  const button = screen.getByRole("button", { name: "Preview voice" });
  await waitFor(() => expect(button).toBeEnabled());
  await user.click(button);
  return screen.findByRole("dialog");
}

/** Numeric companion input a slider parameter renders, by its label. */
function paramInput(dialog: HTMLElement, label: string) {
  return within(dialog).getByLabelText(`${label} value`) as HTMLInputElement;
}

/* Drive the slider rather than typing into the companion input: a controlled
   numeric input commits on every keystroke, so typing "0.35" would land on an
   intermediate value. A change event carries the exact target value. */
function setParam(dialog: HTMLElement, label: string, value: number) {
  const slider = within(dialog).getByRole("slider", { name: label });
  fireEvent.change(slider, { target: { value: String(value) } });
}

beforeEach(() => {
  vi.clearAllMocks();
  window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
  window.HTMLMediaElement.prototype.pause = vi.fn();
  installMocks();
});

describe("Voice preview — provider/model-specific settings", () => {
  it("renders a Voice settings section with the selected model's controls only", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(within(dialog).getByText("Voice settings")).toBeInTheDocument();
    // bulbul:v3 controls (loudness too, at its default).
    expect(paramInput(dialog, "Temperature")).toHaveValue(0.6);
    expect(paramInput(dialog, "Min buffer size")).toHaveValue(50);
    expect(paramInput(dialog, "Loudness")).toHaveValue(1);
    // The v2-only control is absent, not merely disabled.
    expect(within(dialog).queryByLabelText("Pitch value")).not.toBeInTheDocument();
  });

  it("renders numeric settings as sliders with the model's min, max and step", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    const sliders = within(dialog).getAllByRole("slider", { name: "Temperature" });
    expect(sliders[0]).toHaveAttribute("min", "0.01");
    expect(sliders[0]).toHaveAttribute("max", "1");
    expect(sliders[0]).toHaveAttribute("step", "0.01");
  });

  it("shows a fixed parameter as read-only rather than a dead control", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(within(dialog).getByText("Preprocessing")).toBeInTheDocument();
    expect(within(dialog).getByText("Always on")).toBeInTheDocument();
    expect(within(dialog).queryByRole("switch", { name: "Preprocessing" })).not.toBeInTheDocument();
  });

  it("bounds the speaking-speed control to the selected model's range", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    const speed = within(dialog).getByRole("slider", { name: "Speaking speed" });
    expect(speed).toHaveAttribute("min", "0.5");
    expect(speed).toHaveAttribute("max", "2");
  });

  it("hides the speaking-speed control for a model with no speed setting", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["elevenlabs"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview model")).toHaveValue("eleven_flash_v2_5"));
    expect(within(dialog).getByRole("slider", { name: "Speaking speed" })).toBeInTheDocument();

    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["eleven_v3"]);
    await waitFor(() =>
      expect(within(dialog).queryByRole("slider", { name: "Speaking speed" })).not.toBeInTheDocument());
    expect(within(dialog).getByText(/has no speed control/)).toBeInTheDocument();
  });
});

describe("Voice preview — provider/model switching", () => {
  it("v2 → v3 drops pitch, clamps loudness into v3's range and adds temperature", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    // 1–3: select bulbul:v2 and tune its v2-only controls.
    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["bulbul:v2"]);
    await waitFor(() => expect(paramInput(dialog, "Pitch")).toBeInTheDocument());
    expect(paramInput(dialog, "Loudness")).toBeInTheDocument();
    // v2 documents a wider pace range, so its speed slider goes past v3's max.
    expect(within(dialog).getByRole("slider", { name: "Speaking speed" }))
      .toHaveAttribute("max", "2"); // clamped by the canonical platform maximum
    setParam(dialog, "Pitch", 0.5);
    setParam(dialog, "Loudness", 2.8); // legal on v2 (0.3–3.0)
    setParam(dialog, "Min buffer size", 180);

    // 4–8: back to v3.
    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["bulbul:v3"]);
    await waitFor(() =>
      expect(within(dialog).queryByLabelText("Pitch value")).not.toBeInTheDocument());
    // v3 takes loudness too, but only up to 2.5.
    expect(paramInput(dialog, "Loudness")).toHaveValue(2.5);
    // A setting both models share is carried over, not reset.
    expect(paramInput(dialog, "Min buffer size")).toHaveValue(180);
    // v3-only control appears with its documented default.
    expect(paramInput(dialog, "Temperature")).toHaveValue(0.6);
  });

  it("clamps a carried-over value into the new model's narrower range", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["elevenlabs"]);
    await waitFor(() => expect(paramInput(dialog, "Similarity boost")).toBeInTheDocument());
    setParam(dialog, "Stability", 0.9);

    // eleven_v3 takes stability as discrete presets — 0.9 is not one of them,
    // so the value falls back to the new model's default instead of staging a
    // value the provider would reject.
    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["eleven_v3"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Stability")).toHaveValue("0.5"));
  });

  it("does not send settings belonging to the previously selected model", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["bulbul:v2"]);
    await waitFor(() => expect(paramInput(dialog, "Pitch")).toBeInTheDocument());
    setParam(dialog, "Pitch", 0.5);
    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["bulbul:v3"]);
    await waitFor(() => expect(paramInput(dialog, "Temperature")).toBeInTheDocument());

    // Re-select the voice the model switch cleared, then preview.
    await user.click(within(dialog).getByLabelText("Preview voice"));
    await user.click(await within(dialog).findByText("Shubh"));
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));

    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    const params = vi.mocked(api.generateTtsPreview).mock.calls[0][0].params!;
    expect(params).not.toHaveProperty("pitch");
    expect(params).toHaveProperty("loudness", 1); // shared, within v3's range
    expect(params).toHaveProperty("temperature");
  });

  it("resets the draft when the provider changes", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Temperature", 0.9);
    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["elevenlabs"]);

    await waitFor(() =>
      expect(within(dialog).queryByLabelText("Temperature value")).not.toBeInTheDocument());
    // The new provider's defaults, not a translation of the old values.
    expect(paramInput(dialog, "Stability")).toHaveValue(0.5);
    expect(paramInput(dialog, "Similarity boost")).toHaveValue(0.75);
  });
});

describe("Voice preview — draft, apply and save", () => {
  it("previews the unsaved draft values", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Temperature", 0.35);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));

    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.generateTtsPreview).mock.calls[0][0]).toMatchObject({
      provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh",
      params: { temperature: 0.35, min_buffer_size: 50 },
    });
    // Nothing was persisted by previewing.
    expect(api.saveVoiceSettings).not.toHaveBeenCalled();
  });

  it("tuning a slider alone never saves", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Temperature", 0.42);
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));

    expect(api.saveVoiceSettings).not.toHaveBeenCalled();
  });

  it("applying then saving persists exactly the tuned settings", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Temperature", 0.42);
    setParam(dialog, "Min buffer size", 70);
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Applied" })).toBeInTheDocument());
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    const payload = vi.mocked(api.saveVoiceSettings).mock.calls[0][1] as Record<string, unknown>;
    // The untouched loudness rides along at its 1.0 default, which the
    // adapters never send to Sarvam.
    expect(payload.ttsSettings).toEqual({ temperature: 0.42, min_buffer_size: 70, loudness: 1 });
    expect(payload.ttsProvider).toBe("sarvam");
    expect(payload.ttsModel).toBe("bulbul:v3");
  });

  it("applying a provider/model switch stages the new engine too", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["elevenlabs"]);
    await waitFor(() => expect(paramInput(dialog, "Stability")).toBeInTheDocument());
    setParam(dialog, "Stability", 0.65);
    await user.click(within(dialog).getByLabelText("Preview voice"));
    await user.click(await within(dialog).findByText("Rachel"));
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    const payload = vi.mocked(api.saveVoiceSettings).mock.calls[0][1] as Record<string, unknown>;
    expect(payload.ttsProvider).toBe("elevenlabs");
    expect(payload.ttsModel).toBe("eleven_flash_v2_5");
    expect(payload.ttsVoice).toBe("vp-rachel");
    expect(payload.ttsSettings).toMatchObject({ stability: 0.65 });
    // Delivery owns speed, so it is never stored as a provider parameter.
    expect(payload.ttsSettings).not.toHaveProperty("speed");
  });

  it("restores saved settings on reload", async () => {
    installMocks(baseSettings({
      ttsSettings: { temperature: 0.25, min_buffer_size: 90 },
    }));
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(paramInput(dialog, "Temperature")).toHaveValue(0.25);
    expect(paramInput(dialog, "Min buffer size")).toHaveValue(90);
  });

  it("keeps working for a bot with no saved settings", async () => {
    installMocks(baseSettings({ ttsSettings: {} }));
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    // Schema defaults fill in; nothing errors and preview still works.
    expect(paramInput(dialog, "Temperature")).toHaveValue(0.6);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
  });
});

describe("Voice preview — per-language override target", () => {
  /* Both Preview buttons open the SAME modal with the SAME editable controls —
     a per-language launch differs only in where Apply stages the engine. */
  it("offers the identical editable delivery controls as the default-engine preview", async () => {
    installMocks(baseSettings({
      speed: 0.85,
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", params: {} },
      },
    }));
    const user = userEvent.setup();
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");

    const row = screen.getByText("Hindi").closest("li")!;
    const previewBtn = within(row).getByRole("button", { name: "Preview voice for Hindi" });
    await waitFor(() => expect(previewBtn).toBeEnabled());
    await user.click(previewBtn);

    const dialog = await screen.findByRole("dialog");
    // Same four delivery sliders, prefilled from the bot-level tuning.
    for (const name of ["Speaking speed", "Pause between sentences", "Empathy", "Energy"]) {
      expect(within(dialog).getByRole("slider", { name })).toBeInTheDocument();
    }
    expect(within(dialog).getByRole("slider", { name: "Speaking speed" })).toHaveValue("0.85");
    // Engine settings and delivery drafts both drive the preview.
    setParam(dialog, "Temperature", 0.5);
    setParam(dialog, "Pause between sentences", 600);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.generateTtsPreview).mock.calls[0][0]).toMatchObject({
      speed: 0.85, pauseMs: 600, params: { temperature: 0.5 },
    });
  });

  it("applying stages the row's engine params and the bot-level delivery values", async () => {
    installMocks(baseSettings({
      speed: 0.85,
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", params: {} },
      },
    }));
    const user = userEvent.setup();
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");

    const row = screen.getByText("Hindi").closest("li")!;
    const previewBtn = within(row).getByRole("button", { name: "Preview voice for Hindi" });
    await waitFor(() => expect(previewBtn).toBeEnabled());
    await user.click(previewBtn);

    const dialog = await screen.findByRole("dialog");
    setParam(dialog, "Temperature", 0.5);
    setParam(dialog, "Energy", 80);
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    const payload = vi.mocked(api.saveVoiceSettings).mock.calls[0][1] as Record<string, never>;
    // Engine params land on the language row…
    expect(payload.languageVoiceMap["hi-IN"]).toMatchObject({
      provider: "sarvam", model: "bulbul:v3", params: { temperature: 0.5 },
    });
    // …while delivery values stage bot-level, exactly like the other launch:
    // an untouched speed stays as it was, the moved Energy is applied.
    expect(payload.speed).toBe(0.85);
    expect(payload.energy).toBe(80);
  });
});

describe("Voice preview — realtime-only apply targets", () => {
  const rowLaunch = () => baseSettings({
    languageVoiceMap: {
      default: "en-IN",
      "hi-IN": { provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel", params: {} },
    },
  });

  async function openRowPreview(user: ReturnType<typeof userEvent.setup>) {
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");
    const row = screen.getByText("Hindi").closest("li")!;
    const btn = within(row).getByRole("button", { name: "Preview voice for Hindi" });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    return screen.findByRole("dialog");
  }

  it("launched from a language row, non-streaming models are disabled with the reason", async () => {
    installMocks(rowLaunch());
    const user = userEvent.setup();
    const dialog = await openRowPreview(user);

    const option = within(dialog).getByRole("option", {
      name: /Eleven v3 \(expressive\) — no realtime streaming/,
    }) as HTMLOptionElement;
    expect(option.disabled).toBe(true);
  });

  it("launched from the default engine, the same model stays selectable (REST path exists)", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["elevenlabs"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview model")).toHaveValue("eleven_flash_v2_5"));
    const option = within(dialog).getByRole("option", {
      name: "Eleven v3 (expressive)",
    }) as HTMLOptionElement;
    expect(option.disabled).toBe(false);
  });

  it("a stale non-streaming model can be previewed from a row but never applied", async () => {
    installMocks(baseSettings({
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "elevenlabs", model: "eleven_v3", voice: "vp-rachel", params: {} },
      },
    }));
    const user = userEvent.setup();
    const dialog = await openRowPreview(user);

    expect(within(dialog).getByLabelText("Preview model")).toHaveValue("eleven_v3");
    // Generate still works — hearing the model is fine…
    expect(within(dialog).getByRole("button", { name: "Generate" })).toBeEnabled();
    // …but staging it into a realtime slot is blocked with the reason.
    const apply = within(dialog).getByRole("button", { name: "Apply settings" });
    expect(apply).toBeDisabled();
    expect(apply).toHaveAttribute("title", expect.stringMatching(/does not support realtime streaming/));
  });
});

describe("Voice preview — reset to defaults", () => {
  it("offers a per-setting reset only once a value differs from its default", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(
      within(dialog).queryByRole("button", { name: "Reset Temperature to default" }),
    ).not.toBeInTheDocument();

    setParam(dialog, "Temperature", 0.9);
    const reset = await within(dialog).findByRole(
      "button", { name: "Reset Temperature to default" },
    );
    await user.click(reset);
    expect(paramInput(dialog, "Temperature")).toHaveValue(0.6);
  });

  it("resets every setting and the speaking speed at once", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Temperature", 0.9);
    setParam(dialog, "Min buffer size", 200);
    await user.click(within(dialog).getByRole(
      "button", { name: "Reset all voice settings to defaults" },
    ));

    expect(paramInput(dialog, "Temperature")).toHaveValue(0.6);
    expect(paramInput(dialog, "Min buffer size")).toHaveValue(50);
    expect(within(dialog).getByRole("slider", { name: "Speaking speed" })).toHaveValue("1");
  });
});

describe("Voice preview — layout order and delivery tuning drafts", () => {
  it("prefills Sample text from the active Greeting prompt for the selected language", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);
    const sampleText = within(dialog).getByLabelText("Preview sample text");

    await waitFor(() => expect(sampleText).toHaveValue("Hello JP from ईडाएस. I am Shubh."));
    await user.selectOptions(within(dialog).getByLabelText("Preview language"), "hi-IN");
    await waitFor(() => expect(sampleText).toHaveValue(
      "नमस्कार! मैं ईडाएस की तरफ़ से Shubh बोल रहा हूँ। क्या मेरी बात JP जी से हो रही है?",
    ));

    await user.clear(sampleText);
    await user.type(sampleText, "My custom preview line");
    await user.selectOptions(within(dialog).getByLabelText("Preview language"), "en-IN");
    expect(sampleText).toHaveValue("My custom preview line");
  });

  it("puts Sample text after every settings section", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    const sampleText = within(dialog).getByLabelText("Preview sample text");
    for (const label of ["Voice settings", "Delivery tuning", "Pronunciation"]) {
      const section = within(dialog).getByText(label, { exact: true });
      expect(
        section.compareDocumentPosition(sampleText) & Node.DOCUMENT_POSITION_FOLLOWING,
        `${label} should precede Sample text`,
      ).toBeTruthy();
    }
    // …and the provider selection precedes the settings sections.
    const provider = within(dialog).getByLabelText("Preview provider");
    const voiceSettings = within(dialog).getByText("Voice settings", { exact: true });
    expect(provider.compareDocumentPosition(voiceSettings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("renders all four delivery controls and sends the drafts to the preview", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Pause between sentences", 600);
    setParam(dialog, "Energy", 80);
    setParam(dialog, "Empathy", 90);
    setParam(dialog, "Speaking speed", 1.3);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));

    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    const request = vi.mocked(api.generateTtsPreview).mock.calls[0][0];
    expect(request).toMatchObject({ speed: 1.3, pauseMs: 600, energy: 80 });
    // Empathy shapes live LLM replies, not fixed preview text — never sent.
    expect(request).not.toHaveProperty("empathy");
  });

  it("applying stages all delivery values onto the page and save persists them", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    setParam(dialog, "Pause between sentences", 700);
    setParam(dialog, "Empathy", 95);
    setParam(dialog, "Energy", 10);
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    const payload = vi.mocked(api.saveVoiceSettings).mock.calls[0][1] as Record<string, unknown>;
    expect(payload).toMatchObject({ pauseMs: 700, empathy: 95, energy: 10 });
  });
});

describe("Voice preview — per-language voice resolution", () => {
  const withOverride = () => baseSettings({
    languageVoiceMap: {
      default: "en-IN",
      "hi-IN": {
        provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
        params: { stability: 0.9 },
      },
    },
  });

  it("switching to a language with an override previews that engine like a real call", async () => {
    installMocks(withOverride());
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("sarvam");
    await user.selectOptions(within(dialog).getByLabelText("Preview language"), ["hi-IN"]);

    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("elevenlabs"));
    expect(within(dialog).getByLabelText("Preview model")).toHaveValue("eleven_flash_v2_5");
    expect(screen.getByTestId("override-hint")).toHaveTextContent(/hi-IN uses its per-language voice override/);
    // The override's own validated params drive the preview.
    expect(paramInput(dialog, "Stability")).toHaveValue(0.9);

    await user.click(within(dialog).getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.generateTtsPreview).mock.calls[0][0]).toMatchObject({
      provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
      language: "hi-IN", params: { stability: 0.9 },
    });
  });

  it("blocks Apply while a foreign override is previewed, and restores the default engine on switch-back", async () => {
    installMocks(withOverride());
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview language"), ["hi-IN"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("elevenlabs"));
    expect(within(dialog).getByRole("button", { name: "Apply settings" })).toBeDisabled();

    await user.selectOptions(within(dialog).getByLabelText("Preview language"), ["en-IN"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("sarvam"));
    expect(within(dialog).getByLabelText("Preview model")).toHaveValue("bulbul:v3");
    expect(within(dialog).getByRole("button", { name: "Apply settings" })).toBeEnabled();
  });
});

describe("Voice preview — pronunciation dictionary", () => {
  it("renders a named-dictionary selector instead of a raw id input (bulbul:v3)", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(within(dialog).getByText("Pronunciation", { exact: true })).toBeInTheDocument();
    const select = await within(dialog).findByLabelText("Pronunciation dictionary");
    expect(select.tagName).toBe("SELECT");
    // The dictionaries load after the select is on screen: wait for the option.
    expect(await within(dialog).findByRole("option", { name: /Collections Hindi — 3 words/ })).toBeInTheDocument();
    // Never a free-text provider-id box.
    expect(within(dialog).queryByRole("textbox", { name: "Pronunciation dictionary" })).not.toBeInTheDocument();

    await user.selectOptions(select, ["p_5cb7faa6"]);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.generateTtsPreview).mock.calls[0][0].params).toMatchObject({
      dict_id: "p_5cb7faa6",
    });
  });

  it("bulbul:v2 offers a real preprocessing toggle and no pronunciation section", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await user.selectOptions(within(dialog).getByLabelText("Preview model"), ["bulbul:v2"]);
    await waitFor(() =>
      expect(within(dialog).queryByText("Pronunciation", { exact: true })).not.toBeInTheDocument());
    expect(within(dialog).queryByLabelText("Pronunciation dictionary")).not.toBeInTheDocument();
    // v2's preprocessing is a live toggle, not the v3 fixed "Always on" fact.
    expect(within(dialog).getByRole("switch", { name: "Preprocessing" })).toBeInTheDocument();
  });

  it("v3 shows preprocessing as a fixed fact, not an editable toggle", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    expect(within(dialog).getByText("Always on")).toBeInTheDocument();
    expect(within(dialog).queryByRole("switch", { name: "Preprocessing" })).not.toBeInTheDocument();
  });

  it("bounds Min buffer size to the documented Sarvam range", async () => {
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    const slider = within(dialog).getByRole("slider", { name: "Min buffer size" });
    expect(slider).toHaveAttribute("min", "30");
    expect(slider).toHaveAttribute("max", "200");
    // The numeric companion clamps out-of-range entries instead of staging 20.
    setParam(dialog, "Min buffer size", 20);
    expect(paramInput(dialog, "Min buffer size")).toHaveValue(30);
  });
});

describe("Voice preview — pronunciation inheritance and runtime parity", () => {
  const DEFAULT_DICT = "p_5cb7faa6";
  const HINDI_DICT = "p_haier_hi";

  function installDictionarySettings(overrides: Record<string, unknown>) {
    installMocks(baseSettings(overrides));
    vi.mocked(api.listPronunciationDictionaries).mockResolvedValue([
      {
        id: "pd_1", provider: "sarvam", dictId: DEFAULT_DICT, name: "Collections Hindi",
        description: null, languageWordCounts: { "hi-IN": 3 }, createdAt: null, updatedAt: null,
      },
      {
        id: "pd_haier", provider: "sarvam", dictId: HINDI_DICT, name: "Haier Hindi",
        description: null, languageWordCounts: { "hi-IN": 2 }, createdAt: null, updatedAt: null,
      },
    ] as never);
  }

  async function openHindiPreview(user: ReturnType<typeof userEvent.setup>) {
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");
    const row = screen.getByText("Hindi").closest("li")!;
    const button = within(row).getByRole("button", { name: "Preview voice for Hindi" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    return screen.findByRole("dialog");
  }

  async function generate(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
    const previousCalls = vi.mocked(api.generateTtsPreview).mock.calls.length;
    // The audio mock never emits `ended`; stop the previous preview before
    // asking the modal to generate another language's audio.
    const stop = within(dialog).getByRole("button", { name: "Stop" });
    if (!(stop as HTMLButtonElement).disabled) await user.click(stop);
    await user.click(within(dialog).getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalledTimes(previousCalls + 1));
    return vi.mocked(api.generateTtsPreview).mock.calls.at(-1)![0];
  }

  async function applyAndSave(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
    await user.click(within(dialog).getByRole("button", { name: "Apply settings" }));
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    return vi.mocked(api.saveVoiceSettings).mock.calls[0][1] as {
      ttsProvider: string; ttsModel: string; ttsVoice: string;
      ttsSettings: Record<string, unknown>;
      languageVoiceMap: Record<string, { provider: string; model: string; voice: string; params: Record<string, unknown> }>;
    };
  }

  it.each([
    ["missing", { temperature: 0.35 }],
    ["null", { temperature: 0.35, dict_id: null }],
  ])("a language-row preview inherits the default dictionary when dict_id is %s", async (_label, params) => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT, min_buffer_size: 90 },
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", params },
      },
    });
    const user = userEvent.setup();
    const dialog = await openHindiPreview(user);

    const request = await generate(user, dialog);
    expect(request).toMatchObject({
      provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", language: "hi-IN",
      params: { dict_id: DEFAULT_DICT, temperature: 0.35, min_buffer_size: 90 },
    });
    expect(api.saveVoiceSettings).not.toHaveBeenCalled();
  });

  it("switching languages applies different dictionary params even with identical provider, model and voice", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT, temperature: 0.2, min_buffer_size: 90 },
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": {
          provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh",
          params: { dict_id: HINDI_DICT, temperature: 0.4 },
        },
      },
    });
    const user = userEvent.setup();
    const dialog = await openPreview(user);
    await user.selectOptions(within(dialog).getByLabelText("Preview language"), "hi-IN");
    await waitFor(() => expect(paramInput(dialog, "Temperature")).toHaveValue(0.4));

    expect(await generate(user, dialog)).toMatchObject({
      language: "hi-IN", params: { dict_id: HINDI_DICT, temperature: 0.4, min_buffer_size: 90 },
    });

    await user.selectOptions(within(dialog).getByLabelText("Preview language"), "en-IN");
    await waitFor(() => expect(paramInput(dialog, "Temperature")).toHaveValue(0.2));
    expect(await generate(user, dialog)).toMatchObject({
      language: "en-IN", params: { dict_id: DEFAULT_DICT, temperature: 0.2 },
    });
  });

  it("the initial default preview resolves the default locale's override engine and params", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT, temperature: 0.2 },
      languageVoiceMap: {
        default: "hi-IN",
        "hi-IN": {
          provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
          params: { stability: 0.9 },
        },
      },
    });
    const user = userEvent.setup();
    const dialog = await openPreview(user);

    await waitFor(() => expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("elevenlabs"));
    expect(paramInput(dialog, "Stability")).toHaveValue(0.9);
    const request = await generate(user, dialog);
    expect(request).toMatchObject({
      provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
      language: "hi-IN", params: { stability: 0.9 },
    });
    expect(request.params).not.toHaveProperty("dict_id");
    expect(request.params).not.toHaveProperty("temperature");
  });

  it("retains default-locale override params when its model and voice catalogs load after Preview is clicked", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT, temperature: 0.2 },
      languageVoiceMap: {
        default: "hi-IN",
        "hi-IN": {
          provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
          params: { stability: 0.9 },
        },
      },
    });
    let resolveModels!: (models: typeof ELEVEN_MODELS) => void;
    let resolveVoices!: (voices: ReturnType<typeof voice>[]) => void;
    const pendingModels = new Promise<typeof ELEVEN_MODELS>((resolve) => { resolveModels = resolve; });
    const pendingVoices = new Promise<ReturnType<typeof voice>[]>((resolve) => { resolveVoices = resolve; });
    vi.mocked(api.listProviderModels).mockImplementation(((_cap: string, provider: string) =>
      provider === "elevenlabs" ? pendingModels : Promise.resolve(SARVAM_MODELS)) as never);
    vi.mocked(api.listProviderVoices).mockImplementation(((provider: string) =>
      provider === "elevenlabs" ? pendingVoices
        : Promise.resolve([voice("vp-shubh", "Shubh", ["bulbul:v3", "bulbul:v2"])])) as never);
    const user = userEvent.setup();
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");
    await waitFor(() => expect(api.listProviderModels).toHaveBeenCalledWith("tts", "elevenlabs"));
    await waitFor(() => expect(api.listProviderVoices).toHaveBeenCalledWith("elevenlabs"));
    const button = screen.getByRole("button", { name: "Preview voice" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);

    await act(async () => {
      resolveModels(ELEVEN_MODELS);
      resolveVoices([voice("vp-rachel", "Rachel", ["eleven_flash_v2_5", "eleven_v3"], "elevenlabs")]);
    });
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("elevenlabs");
    expect(paramInput(dialog, "Stability")).toHaveValue(0.9);
    const request = await generate(user, dialog);
    expect(request).toMatchObject({
      provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
      language: "hi-IN", params: { stability: 0.9 },
    });
    expect(request.params).not.toHaveProperty("dict_id");
    expect(request.params).not.toHaveProperty("temperature");
    expect(api.saveVoiceSettings).not.toHaveBeenCalled();
  });

  it("a failed override model catalog blocks Preview and leaves saved dictionary settings intact", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT, temperature: 0.2 },
      languageVoiceMap: {
        default: "hi-IN",
        "hi-IN": {
          provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
          params: { stability: 0.9 },
        },
      },
    });
    vi.mocked(api.listProviderModels).mockImplementation(((_cap: string, provider: string) =>
      provider === "elevenlabs" ? Promise.reject(new Error("Model catalog unavailable"))
        : Promise.resolve(SARVAM_MODELS)) as never);
    const user = userEvent.setup();
    render(<VoiceTab bot={BOT} />);
    await screen.findByText("Hindi");
    await waitFor(() => expect(api.listProviderModels).toHaveBeenCalledWith("tts", "elevenlabs"));
    const attemptsBeforePreview = vi.mocked(api.listProviderModels).mock.calls
      .filter(([, provider]) => provider === "elevenlabs").length;
    const button = screen.getByRole("button", { name: "Preview voice" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(vi.mocked(api.listProviderModels).mock.calls
      .filter(([, provider]) => provider === "elevenlabs").length).toBeGreaterThan(attemptsBeforePreview));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply settings" })).not.toBeInTheDocument();
    expect(api.generateTtsPreview).not.toHaveBeenCalled();
    expect(api.saveVoiceSettings).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Save voice settings" }));
    await waitFor(() => expect(api.saveVoiceSettings).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.saveVoiceSettings).mock.calls[0][1]).toMatchObject({
      ttsProvider: "sarvam", ttsModel: "bulbul:v3",
      ttsSettings: { dict_id: DEFAULT_DICT, temperature: 0.2 },
      languageVoiceMap: {
        "hi-IN": {
          provider: "elevenlabs", model: "eleven_flash_v2_5", voice: "vp-rachel",
          params: { stability: 0.9 },
        },
      },
    });
  });

  it("None on a language row disables the inherited dictionary on the wire and persists an explicit disable", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT },
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", params: {} },
      },
    });
    const user = userEvent.setup();
    const dialog = await openHindiPreview(user);
    const selector = await within(dialog).findByLabelText("Pronunciation dictionary");
    const none = within(selector).getByRole("option", { name: /^None/ });
    await user.selectOptions(selector, none);

    // The preview endpoint receives a disable marker or no dictionary; the
    // provider adapter must omit an empty dictionary from the actual request.
    expect((await generate(user, dialog)).params?.dict_id ?? "").toBe("");
    const payload = await applyAndSave(user, dialog);
    expect(payload.ttsSettings).toMatchObject({ dict_id: DEFAULT_DICT });
    expect(payload.languageVoiceMap["hi-IN"].params.dict_id).toBe("");
  });

  it("Inherit default dictionary restores the base dictionary without copying an explicit language dictionary", async () => {
    installDictionarySettings({
      ttsSettings: { dict_id: DEFAULT_DICT },
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": { provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh", params: { dict_id: "" } },
      },
    });
    const user = userEvent.setup();
    const dialog = await openHindiPreview(user);
    const selector = await within(dialog).findByLabelText("Pronunciation dictionary");
    const inherit = within(selector).getByRole("option", { name: /Inherit default dictionary/i });
    await user.selectOptions(selector, inherit);

    expect(await generate(user, dialog)).toMatchObject({ params: { dict_id: DEFAULT_DICT } });
    const payload = await applyAndSave(user, dialog);
    expect(payload.ttsSettings).toMatchObject({ dict_id: DEFAULT_DICT });
    expect(payload.languageVoiceMap["hi-IN"].params.dict_id ?? null).toBeNull();
  });

  it("None on a different-model language override persists an explicit disable without offering inheritance", async () => {
    installDictionarySettings({
      ttsModel: "bulbul:v2", ttsSettings: { pitch: 0.4 },
      languageVoiceMap: {
        default: "en-IN",
        "hi-IN": {
          provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh",
          params: { dict_id: HINDI_DICT, temperature: 0.3 },
        },
      },
    });
    const user = userEvent.setup();
    const dialog = await openHindiPreview(user);
    const selector = await within(dialog).findByLabelText("Pronunciation dictionary");
    expect(within(selector).queryByRole("option", { name: /Inherit default dictionary/i }))
      .not.toBeInTheDocument();
    await user.selectOptions(selector, within(selector).getByRole("option", { name: /^None/ }));

    expect((await generate(user, dialog)).params?.dict_id ?? "").toBe("");
    const payload = await applyAndSave(user, dialog);
    expect(payload.ttsModel).toBe("bulbul:v2");
    expect(payload.ttsSettings).toEqual({ pitch: 0.4 });
    expect(payload.languageVoiceMap["hi-IN"].params).toMatchObject({ dict_id: "", temperature: 0.3 });
  });

  it("applying the initial default-locale override stages its dictionary on that language and preserves the base engine", async () => {
    installDictionarySettings({
      ttsModel: "bulbul:v2", ttsSettings: { pitch: 0.4, min_buffer_size: 90 },
      languageVoiceMap: {
        default: "hi-IN",
        "hi-IN": {
          provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh",
          params: { temperature: 0.3 },
        },
      },
    });
    const user = userEvent.setup();
    const dialog = await openPreview(user);
    await waitFor(() => expect(within(dialog).getByLabelText("Preview model")).toHaveValue("bulbul:v3"));
    const selector = await within(dialog).findByLabelText("Pronunciation dictionary");
    await user.selectOptions(selector, HINDI_DICT);
    expect(await generate(user, dialog)).toMatchObject({
      model: "bulbul:v3", language: "hi-IN", params: { dict_id: HINDI_DICT, temperature: 0.3 },
    });
    expect(api.saveVoiceSettings).not.toHaveBeenCalled();

    const payload = await applyAndSave(user, dialog);
    expect(payload).toMatchObject({
      ttsProvider: "sarvam", ttsModel: "bulbul:v2", ttsVoice: "vp-shubh",
      ttsSettings: { pitch: 0.4, min_buffer_size: 90 },
    });
    expect(payload.ttsSettings).not.toHaveProperty("dict_id");
    expect(payload.languageVoiceMap["hi-IN"]).toMatchObject({
      provider: "sarvam", model: "bulbul:v3", voice: "vp-shubh",
      params: { dict_id: HINDI_DICT, temperature: 0.3 },
    });
  });
});

/* Deepgram TTS in the preview modal.

   Deepgram is the provider that makes the filtering rules matter: its Aura
   voices speak no Indian language at all, so a bot whose languages are
   English (India) + Hindi can preview only one of them on Deepgram. The
   catalog is the source of truth for that — the UI never hardcodes it. */
describe("Voice preview — Deepgram", () => {
  const DEEPGRAM_MODELS = [
    {
      code: "aura-2", displayName: "Aura-2 (streaming)", isDefault: true,
      capability: "tts", streaming: true, speedRange: [0.7, 1.5] as [number, number],
      description: "Deepgram Aura-2 low-latency neural voices.",
      paramsSchema: {
        speed: { type: "number", min: 0.7, max: 1.5, step: 0.05, default: 1, label: "Speed" },
        region: {
          type: "enum", values: ["default", "global", "in", "eu", "au"],
          default: "default", label: "Region",
        },
      },
    },
    {
      code: "aura", displayName: "Aura v1 (English, legacy)", isDefault: false,
      capability: "tts", streaming: true, speedRange: [0.7, 1.5] as [number, number],
      paramsSchema: {
        speed: { type: "number", min: 0.7, max: 1.5, step: 0.05, default: 1, label: "Speed" },
      },
    },
  ];

  const dgVoice = (id: string, name: string, modelCodes: string[]) => ({
    ...voice(id, name, modelCodes, "deepgram"),
    providerVoiceId: id.replace("vp-dg-", "aura-2-") + "-en",
  });

  function installDeepgramMocks() {
    installMocks();
    vi.mocked(api.getProviderCatalog).mockResolvedValue({
      stt: [], llm: [],
      tts: [
        { code: "sarvam", name: "Sarvam AI", capability: "tts", description: "", requiresApiKey: true, hasCredentials: true },
        { code: "elevenlabs", name: "ElevenLabs", capability: "tts", description: "", requiresApiKey: true, hasCredentials: true },
        { code: "deepgram", name: "Deepgram", capability: "tts", description: "", requiresApiKey: true, hasCredentials: true },
      ],
    } as never);
    vi.mocked(api.listProviderModels).mockImplementation(((_cap: string, provider: string) =>
      Promise.resolve(provider === "sarvam" ? SARVAM_MODELS
        : provider === "elevenlabs" ? ELEVEN_MODELS
          : provider === "deepgram" ? DEEPGRAM_MODELS : [])) as never);
    vi.mocked(api.listProviderVoices).mockImplementation(((provider: string) =>
      Promise.resolve(provider === "sarvam"
        ? [voice("vp-shubh", "Shubh", ["bulbul:v3", "bulbul:v2"])]
        : provider === "elevenlabs"
          ? [voice("vp-rachel", "Rachel", ["eleven_flash_v2_5", "eleven_v3"], "elevenlabs")]
          : provider === "deepgram"
            ? [dgVoice("vp-dg-thalia", "Thalia", ["aura-2"]),
               dgVoice("vp-dg-zeus", "Zeus", ["aura-2"])]
            : [])) as never);
    /* The catalog answers what each model speaks. Deepgram's Aura models
       reach exactly one of this bot's languages. */
    vi.mocked(api.getModelLanguages).mockImplementation((
      (_cap: string, provider: string) => Promise.resolve(
        provider === "deepgram"
          ? {
            languages: [{ code: "en-IN", name: "English (India)", nativeName: "English" }],
            supportsAutoDetect: false, languageAgnostic: false,
          }
          : { languages: [], supportsAutoDetect: true, languageAgnostic: true },
      )) as never);
  }

  beforeEach(() => {
    vi.clearAllMocks();
    window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
    window.HTMLMediaElement.prototype.pause = vi.fn();
    installDeepgramMocks();
  });

  async function selectDeepgram(user: ReturnType<typeof userEvent.setup>) {
    const dialog = await openPreview(user);
    await user.selectOptions(within(dialog).getByLabelText("Preview provider"), ["deepgram"]);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview model")).toHaveValue("aura-2"));
    return dialog;
  }

  it("selecting Deepgram shows only Deepgram models and voices", async () => {
    const user = userEvent.setup();
    const dialog = await selectDeepgram(user);

    const models = within(within(dialog).getByLabelText("Preview model"))
      .getAllByRole("option").map((o) => o.textContent);
    expect(models).toEqual(
      expect.arrayContaining(["Aura-2 (streaming)", "Aura v1 (English, legacy)"]));
    expect(models.join(" ")).not.toMatch(/Bulbul|Eleven/);

    await user.click(within(dialog).getByLabelText("Preview voice"));
    const voiceNames = within(dialog).getAllByRole("option").map((o) => o.textContent);
    expect(voiceNames.join(" ")).toContain("Thalia");
    expect(voiceNames.join(" ")).toContain("Zeus");
    expect(voiceNames.join(" ")).not.toMatch(/Shubh|Rachel/);
  });

  it("languages are filtered to what the selected Deepgram model speaks", async () => {
    const user = userEvent.setup();
    const dialog = await selectDeepgram(user);

    const languageSelect = within(dialog).getByLabelText("Preview language");
    await waitFor(() => {
      const offered = within(languageSelect).getAllByRole("option").map((o) => o.textContent);
      expect(offered).toEqual(["en-IN"]);
    });
    // The omission is explained rather than silent — Deepgram has no Hindi
    // voice, so the operator is told to map Hindi to another engine.
    expect(within(dialog).getByText(/does not speak hi-IN/)).toBeInTheDocument();
  });

  it("choosing a language does not switch the provider away from Deepgram", async () => {
    const user = userEvent.setup();
    const dialog = await selectDeepgram(user);
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Preview language")).toHaveValue("en-IN"));

    await user.selectOptions(within(dialog).getByLabelText("Preview language"), ["en-IN"]);

    expect(within(dialog).getByLabelText("Preview provider")).toHaveValue("deepgram");
    expect(within(dialog).getByLabelText("Preview model")).toHaveValue("aura-2");
  });

  it("previews with the Deepgram engine and its own parameters", async () => {
    const user = userEvent.setup();
    const dialog = await selectDeepgram(user);
    await user.click(within(dialog).getByLabelText("Preview voice"));
    await user.click(await within(dialog).findByRole("option", { name: /Thalia/ }));

    await user.click(within(dialog).getByRole("button", { name: /Generate/i }));
    await waitFor(() => expect(api.generateTtsPreview).toHaveBeenCalled());
    const body = vi.mocked(api.generateTtsPreview).mock.calls.at(-1)![0];
    expect(body.provider).toBe("deepgram");
    expect(body.model).toBe("aura-2");
    expect(body.voice).toBe("vp-dg-thalia");
    expect(body.language).toBe("en-IN");
    // Sarvam/ElevenLabs parameters must never ride along to Deepgram.
    expect(Object.keys(body.params ?? {})).not.toContain("pace");
    expect(Object.keys(body.params ?? {})).not.toContain("stability");
  });

  it("surfaces the server's validation error for an invalid combination", async () => {
    const user = userEvent.setup();
    vi.mocked(api.generateTtsPreview).mockRejectedValue(
      new Error("Deepgram model 'aura-2' does not support language 'hi-IN'."));
    const dialog = await selectDeepgram(user);
    await user.click(within(dialog).getByLabelText("Preview voice"));
    await user.click(await within(dialog).findByRole("option", { name: /Thalia/ }));

    await user.click(within(dialog).getByRole("button", { name: /Generate/i }));
    expect(await within(dialog).findByText(/does not support language 'hi-IN'/))
      .toBeInTheDocument();
  });

  it("the speaking-speed control uses Deepgram's documented range", async () => {
    const user = userEvent.setup();
    const dialog = await selectDeepgram(user);
    const slider = await within(dialog).findByRole("slider", { name: "Speaking speed" });
    expect(slider).toHaveAttribute("min", "0.7");
    expect(slider).toHaveAttribute("max", "1.5");
  });
});
