/* Key terms of an STT model that supports them (Sarvam saaras:v4), as one
   block: the operator's own list, and the switch for the automatic list.

   Two different lists can reach the recognizer, never both
   (shared/bot_config.py `_derived_stt_keyterms`, voice_runtime/pipeline.py):
   - the list entered here is sent exactly as written;
   - with no list entered, and the automatic switch on, the platform sends the
     words that recur most in the bot's workflow options and intent samples.

   The automatic switch is ON when nothing is stored. It is written only when
   someone uses the toggle, so a bot that never chose keeps following the
   platform default, and "Use default" removes the stored choice again.

   Everything shown comes from the model's catalog schema: a model without
   `keyterms` shows nothing, and a catalog without the automatic switches
   shows the list alone (the API would reject a switch it does not know). */

import type { ParamSpec, ProviderSettings, ProviderSettingValue } from "@/types/domain";
import { Toggle } from "@/components/ui";
import { ParamField } from "@/components/ProviderParams";
import {
  KEYTERMS_AUTO_DEFAULT, KEYTERMS_AUTO_KEY, KEYTERMS_AUTO_SCOPE_KEY,
  KEYTERMS_AUTO_YES_NO_KEY, KEYTERMS_KEY, STT_KEYTERM_KEYS,
} from "@/components/sttKeytermKeys";

export interface AutoKeytermsState {
  /** The automatic switch as the runtime reads it. */
  enabled: boolean;
  source: "explicit" | "default";
  /** Own key terms entered: the runtime sends those and ignores the switch. */
  manualCount: number;
  /** True when a call would be given the automatic list. */
  inUse: boolean;
}

export function autoKeytermsState(settings: ProviderSettings | undefined): AutoKeytermsState {
  const stored = settings?.[KEYTERMS_AUTO_KEY];
  const explicit = typeof stored === "boolean" ? stored : null;
  const enabled = explicit ?? KEYTERMS_AUTO_DEFAULT;
  const list = settings?.[KEYTERMS_KEY];
  const manualCount = Array.isArray(list) ? list.length : 0;
  return {
    enabled,
    source: explicit === null ? "default" : "explicit",
    manualCount,
    inUse: enabled && manualCount === 0,
  };
}

/** The key-term settings in `settings`, for carrying a choice across a model
    that has no key terms (see VoiceTab `changeSttModel`). */
export function pickKeytermSettings(settings: ProviderSettings | undefined): ProviderSettings {
  const out: ProviderSettings = {};
  for (const [key, value] of Object.entries(settings ?? {})) {
    if (STT_KEYTERM_KEYS.has(key) && value !== undefined) out[key] = value;
  }
  return out;
}

/** True when the model's schema offers key terms at all. */
export function supportsKeyterms(schema: Record<string, ParamSpec> | undefined): boolean {
  return Boolean(schema?.[KEYTERMS_KEY]);
}

export function SttKeytermsControl({ schema, settings, onChange, disabled }: {
  schema: Record<string, ParamSpec> | undefined;
  settings: ProviderSettings;
  onChange: (next: ProviderSettings) => void;
  disabled?: boolean;
}) {
  const listSpec = schema?.[KEYTERMS_KEY];
  if (!listSpec) return null;
  const autoSpec = schema?.[KEYTERMS_AUTO_KEY];
  const scopeSpec = schema?.[KEYTERMS_AUTO_SCOPE_KEY];
  const yesNoSpec = schema?.[KEYTERMS_AUTO_YES_NO_KEY];
  const state = autoKeytermsState(settings);

  const set = (key: string, value: ProviderSettingValue | undefined) => {
    const next = { ...settings };
    if (value === undefined) delete next[key];
    else next[key] = value;
    onChange(next);
  };

  const hint = state.manualCount > 0
    ? `Not used: the ${state.manualCount === 1 ? "key term" : `${state.manualCount} key terms`} entered above ${state.manualCount === 1 ? "is" : "are"} sent instead.`
    : state.enabled
      ? "No key terms are entered above, so the words that recur most in this bot's workflow options and intent samples are sent as key terms. Turn this off if transcripts show words callers did not say."
      : "Off: no automatic key terms are sent. Recognition is biased only by key terms entered above.";
  const sourceText = state.source === "explicit"
    ? `Set manually to ${state.enabled ? "on" : "off"}.`
    : `Platform default: ${KEYTERMS_AUTO_DEFAULT ? "on" : "off"}.`;

  return (
    <div className="col gap-12" data-testid="stt-keyterms">
      <ParamField
        spec={listSpec} value={settings[KEYTERMS_KEY]}
        onChange={(v) => set(KEYTERMS_KEY, v)}
      />
      {autoSpec && (
        <div className="col gap-4" data-testid="stt-keyterms-auto">
          <div className="row-between">
            <div className="col gap-2">
              <span className="field-label">Automatic key terms</span>
              <span className="field-hint" data-testid="stt-keyterms-auto-hint">{hint}</span>
            </div>
            <Toggle
              checked={state.enabled}
              onChange={(v) => set(KEYTERMS_AUTO_KEY, v)}
              label="Automatic key terms"
              disabled={disabled}
            />
          </div>
          <div className="row gap-8" style={{ alignItems: "center", flexWrap: "wrap" }}>
            <span className="t-sub" style={{ fontSize: 12 }} data-testid="stt-keyterms-auto-source">{sourceText}</span>
            {state.source === "explicit" && !disabled && (
              <button type="button" className="stt-auto-detect-reset"
                onClick={() => set(KEYTERMS_AUTO_KEY, undefined)}
                aria-label="Use the platform default for automatic key terms">
                Use default
              </button>
            )}
          </div>
          {state.enabled && (scopeSpec || yesNoSpec) && (
            <details>
              <summary className="t-label" style={{ cursor: "pointer" }}>Automatic list options</summary>
              <div className="col gap-12" style={{ marginTop: 10 }}>
                {scopeSpec && (
                  <ParamField
                    spec={scopeSpec} value={settings[KEYTERMS_AUTO_SCOPE_KEY]}
                    onChange={(v) => set(KEYTERMS_AUTO_SCOPE_KEY, v)}
                  />
                )}
                {yesNoSpec && (
                  <ParamField
                    spec={yesNoSpec} value={settings[KEYTERMS_AUTO_YES_NO_KEY]}
                    onChange={(v) => set(KEYTERMS_AUTO_YES_NO_KEY, v)}
                  />
                )}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  );
}
