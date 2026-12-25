/* Key-term block of an STT model that supports key terms (Sarvam saaras:v4):
   - the own list and the automatic switch render together, from the schema;
   - the automatic switch is ON when nothing is stored and is written only
     when someone uses the toggle; "Use default" removes the stored choice;
   - an entered list makes the automatic one unused, and the text says so;
   - ProviderParams never pre-fills the three switches, never renders them
     generically, and carries an explicit choice across a model switch;
   - a catalog without the switches shows the list alone. */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  SttKeytermsControl, autoKeytermsState, pickKeytermSettings, supportsKeyterms,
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
  it("is on by default, and an explicit value wins", () => {
    expect(autoKeytermsState({})).toEqual({ enabled: true, source: "default", manualCount: 0, inUse: true });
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

  it("picks only the key-term settings", () => {
    expect(pickKeytermSettings({ mode: "transcribe", keyterms: ["Zepto"], keyterms_auto: false }))
      .toEqual({ keyterms: ["Zepto"], keyterms_auto: false });
    expect(supportsKeyterms(V3)).toBe(false);
    expect(supportsKeyterms(V4)).toBe(true);
  });
});

describe("ProviderParams and the automatic switches", () => {
  it("never pre-fills them: choosing a model does not write 'on' into a bot", () => {
    expect(schemaDefaults(V4)).toEqual({ mode: "transcribe", vad_signals: true });
  });

  it("carries explicit choices to a model that has them and drops them elsewhere", () => {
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

  it("shows the list alone when the catalog has no automatic switches", () => {
    render(<SttKeytermsControl schema={V4_LIST_ONLY} settings={{}} onChange={() => {}} />);
    expect(screen.getByLabelText("Key terms (saaras:v4)")).toBeInTheDocument();
    expect(screen.queryByTestId("stt-keyterms-auto")).not.toBeInTheDocument();
  });

  it("is on by default and says the automatic list is sent", () => {
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe" }} onChange={() => {}} />);
    expect(toggle()).toBeChecked();
    expect(screen.getByTestId("stt-keyterms-auto-source")).toHaveTextContent("Platform default: on.");
    expect(screen.getByTestId("stt-keyterms-auto-hint")).toHaveTextContent(/are sent as key terms/);
    expect(screen.queryByRole("button", { name: /platform default/i })).not.toBeInTheDocument();
  });

  it("turning it off writes an explicit false and keeps every other setting", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe" }} onChange={onChange} />);
    await userEvent.click(toggle());
    expect(onChange).toHaveBeenCalledWith({ mode: "transcribe", keyterms_auto: false });
  });

  it("shows a stored off, hides the list options, and 'Use default' removes the key", async () => {
    const onChange = vi.fn();
    render(<SttKeytermsControl schema={V4} settings={{ mode: "transcribe", keyterms_auto: false }} onChange={onChange} />);
    expect(toggle()).not.toBeChecked();
    expect(screen.getByTestId("stt-keyterms-auto-source")).toHaveTextContent("Set manually to off.");
    expect(screen.getByTestId("stt-keyterms-auto-hint")).toHaveTextContent(/no automatic key terms are sent/);
    expect(screen.queryByText("Automatic list options")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /platform default/i }));
    expect(onChange).toHaveBeenCalledWith({ mode: "transcribe" });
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
    expect(screen.queryByRole("button", { name: /platform default/i })).not.toBeInTheDocument();
  });
});
