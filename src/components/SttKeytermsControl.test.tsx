/* Key-term block of an STT model that supports key terms (Sarvam saaras:v4):
   - the own list and the automatic switch render together;
   - a bot with nothing stored (older than the off-by-default rule) shows the
     list ON, as the runtime treats it, and says why; the toggle writes an
     explicit on/off;
   - an entered list makes the automatic one unused, and the text says so;
   - ProviderParams never pre-fills the three switches and never renders
     them generically;
   - the switches are the bot's: a model change never drops them, whether or
     not the new model's schema describes them;
   - the toggle does not need the catalog to list the switches. */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  SttKeytermsControl, autoKeytermsState, keepAutoKeytermSettings, pickAutoKeytermSettings,
  supportsKeyterms,
} from "@/components/SttKeytermsControl";
import { STT_KEYTERM_KEYS } from "@/components/sttKeytermKeys";
import { ParamFields, reconcileSettings, schemaDefaults } from "@/components/ProviderParams";
import type { ParamSpec } from "@/types/domain";

/* Mirrors the saaras:v4 catalog schema after migration 82db4f6a8c13. */
const V3: Record<string, ParamSpec> = {
  mode: { type: "enum", values: ["transcribe", "translate"], default: "transcribe", label: "Mode" },
  vad_signals: { type: "boolean", default: true, label: "VAD signals" },
};
const V4_LIST_ONLY: Record<string, ParamSpec> = {
  ...V3,
  keyterms: {
    type: "string_list", max_items: 50, max_length: 64, optional: true, multiline: true,
    label: "Key terms (saaras:v4)",
  },
};
const V4: Record<string, ParamSpec> = {
  ...V4_LIST_ONLY,
  keyterms_auto: { type: "boolean", default: true, advanced: true, label: "Automatic key terms" },
  keyterms_auto_yes_no: {
    type: "boolean", default: false, advanced: true,
    label: "Include yes/no words in automatic key terms",
  },
  keyterms_auto_scope: {
    type: "enum", values: ["vocabulary", "names"], default: "vocabulary", advanced: true,
    label: "Automatic key terms: what to include",
  },
};

const toggle = () => screen.getByRole("switch", { name: "Automatic key terms" });

describe("automatic key-term state", () => {
  it("is on for a bot with nothing stored, and an explicit value wins", () => {
    expect(autoKeytermsState({})).toEqual({ enabled: true, source: "unset", manualCount: 0, inUse: true });
    expect(autoKeytermsState({ keyterms_auto: false })).toMatchObject({
      enabled: false, source: "explicit", inUse: false,
    });
    expect(autoKeytermsState({ keyterms_auto: true })).toMatchObject({ enabled: true, source: "explicit" });
  });

  it("an entered list means the automatic one is not used", () => {
    expect(autoKeytermsState({ keyterms: ["Zepto", "New Delhi"] })).toMatchObject({
      enabled: true, manualCount: 2, inUse: false,
    });
  });

  it("picks only the bot's switches, not the model's own list", () => {
    expect(pickAutoKeytermSettings({
      mode: "transcribe", keyterms: ["Zepto"], keyterms_auto: false, keyterms_auto_scope: "names",
    })).toEqual({ keyterms_auto: false, keyterms_auto_scope: "names" });
    expect(supportsKeyterms(V3)).toBe(false);
    expect(supportsKeyterms(V4)).toBe(true);
  });

  it("a model change keeps the bot's switches on a model that does not describe them", () => {
    const chosen = { mode: "transcribe", keyterms: ["Zepto"], keyterms_auto: false, keyterms_auto_scope: "names" };
    // saaras:v3 has no key terms: its own list goes, the bot's switches stay.
    expect(keepAutoKeytermSettings(V3, chosen, reconcileSettings(V3, chosen))).toEqual({
      mode: "transcribe", vad_signals: true, keyterms_auto: false, keyterms_auto_scope: "names",
    });
    // Where the schema describes a switch, the value checked against it stands.
    expect(keepAutoKeytermSettings(V4, chosen, reconcileSettings(V4, chosen))).toEqual({
      mode: "transcribe", vad_signals: true,
      keyterms: ["Zepto"], keyterms_auto: false, keyterms_auto_scope: "names",
    });
    expect(keepAutoKeytermSettings(V4, { keyterms_auto_scope: "everything" }, reconcileSettings(V4, {})))
      .toEqual({ mode: "transcribe", vad_signals: true });
    // A bot that never chose gets nothing written.
    expect(keepAutoKeytermSettings(V3, { mode: "transcribe" }, reconcileSettings(V3, {})))
      .toEqual({ mode: "transcribe", vad_signals: true });
  });
});

describe("ProviderParams and the automatic switches", () => {
  it("never pre-fills them: choosing a model does not write 'on' into a bot", () => {
    expect(schemaDefaults(V4)).toEqual({ mode: "transcribe", vad_signals: true });
  });

  it("on its own keeps only what the new model's schema defines", () => {
    const chosen = { mode: "transcribe", keyterms: ["Zepto"], keyterms_auto: false, keyterms_auto_scope: "names" };
    expect(reconcileSettings(V4, chosen)).toEqual({
      mode: "transcribe", vad_signals: true,
      keyterms: ["Zepto"], keyterms_auto: false, keyterms_auto_scope: "names",
    });
    expect(reconcileSettings(V3, chosen)).toEqual({ mode: "transcribe", vad_signals: true });
  });

  it("drops a stored value the new model's schema does not allow", () => {
    expect(reconcileSettings(V4, { keyterms_auto: "no", keyterms_auto_scope: "everything" }))
      .toEqual({ mode: "transcribe", vad_signals: true });
  });

  it("never renders the switches generically, and leaves the list out when told to", () => {
    const { unmount } = render(<ParamFields schema={V4} values={{}} onChange={() => {}} />);
    expect(screen.queryByText("Automatic key terms")).not.toBeInTheDocument();
    expect(screen.queryByText("Include yes/no words in automatic key terms")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Key terms (saaras:v4)")).toBeInTheDocument();
    unmount();
    render(<ParamFields schema={V4} values={{}} onChange={() => {}} exclude={STT_KEYTERM_KEYS} />);
    expect(screen.queryByLabelText("Key terms (saaras:v4)")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Mode")).toBeInTheDocument();
  });
});

describe("SttKeytermsControl", () => {
  it("renders nothing for a model without key terms", () => {
    const { container } = render(<SttKeytermsControl schema={V3} settings={{}} onChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("offers the toggle even when the catalog does not list the switches", async () => {
    // The API keeps the switch for every model; only the two list options
    // need the catalog's description.
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4_LIST_ONLY} settings={{}} onChange={onChange} />);
    expect(screen.getByLabelText("Key terms (saaras:v4)")).toBeInTheDocument();
    expect(screen.queryByText("Automatic list options")).not.toBeInTheDocument();
    await userEvent.click(toggle());
    expect(onChange).toHaveBeenCalledWith({ keyterms_auto: false });
  });

  it("a bot with nothing stored shows the list on, and says why", () => {
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe" }} onChange={() => {}} />);
    expect(toggle()).toBeChecked();
    expect(screen.getByTestId("stt-keyterms-auto-unset")).toHaveTextContent(/Never set for this bot/);
    expect(screen.getByTestId("stt-keyterms-auto-hint")).toHaveTextContent(/are sent as key terms/);
  });

  it("a new bot (created with an explicit off) shows it off, with no such note", () => {
    render(<SttKeytermsControl schema={V4} settings={{ keyterms_auto: false }} onChange={() => {}} />);
    expect(toggle()).not.toBeChecked();
    expect(screen.queryByTestId("stt-keyterms-auto-unset")).not.toBeInTheDocument();
  });

  it("turning it off writes an explicit false and keeps every other setting", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe" }} onChange={onChange} />);
    await userEvent.click(toggle());
    expect(onChange).toHaveBeenCalledWith({ mode: "transcribe", keyterms_auto: false });
  });

  it("shows a stored off, hides the list options, and offers no way to forget the choice", () => {
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe", keyterms_auto: false }} onChange={() => {}} />);
    expect(toggle()).not.toBeChecked();
    expect(screen.getByTestId("stt-keyterms-auto-hint")).toHaveTextContent(/no automatic key terms are sent/);
    expect(screen.queryByText("Automatic list options")).not.toBeInTheDocument();
    // "Use default" would hand the bot back to the list being on.
    expect(screen.queryByRole("button", { name: /default/i })).not.toBeInTheDocument();
  });

  it("turning it back on writes an explicit true", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{ keyterms_auto: false }} onChange={onChange} />);
    await userEvent.click(toggle());
    expect(onChange).toHaveBeenCalledWith({ keyterms_auto: true });
  });

  it("says the automatic list is not used while own key terms are entered", () => {
    render(<SttKeytermsControl schema={V4} settings={{ keyterms: ["Pristyn Care", "piles"] }} onChange={() => {}} />);
    expect(screen.getByTestId("stt-keyterms-auto-hint")).toHaveTextContent("Not used: the 2 key terms entered above are sent instead.");
    expect(screen.getByLabelText("Key terms (saaras:v4)")).toHaveValue("Pristyn Care\npiles");
  });

  it("own key terms are edited in the same block and stored as a list", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{ keyterms_auto: false }} onChange={onChange} />);
    await userEvent.type(screen.getByLabelText("Key terms (saaras:v4)"), "Zepto");
    expect(onChange).toHaveBeenLastCalledWith({ keyterms_auto: false, keyterms: ["Zepto"] });
  });

  it("the scope and yes/no options are written only when chosen", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{}} onChange={onChange} />);
    const options = screen.getByText("Automatic list options").closest("details")!;
    await userEvent.click(screen.getByText("Automatic list options"));
    await userEvent.selectOptions(
      within(options).getByLabelText("Automatic key terms: what to include"), ["names"]);
    expect(onChange).toHaveBeenLastCalledWith({ keyterms_auto_scope: "names" });
    await userEvent.click(within(options).getByRole("switch", { name: "Include yes/no words in automatic key terms" }));
    expect(onChange).toHaveBeenLastCalledWith({ keyterms_auto_yes_no: true });
  });

  it("a user who may not manage voices cannot flip the switch", () => {
    render(<SttKeytermsControl schema={V4} settings={{ keyterms_auto: false }} onChange={() => {}} disabled />);
    expect(toggle()).toBeDisabled();
  });
});
