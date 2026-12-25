/* Key terms of an STT model that supports them (Sarvam saaras:v4), as one
   block: the operator's own list, and the switch for the automatic list.

   Two different lists can reach the recognizer, never both
   (shared/bot_config.py `_derived_stt_keyterms`, voice_runtime/pipeline.py):
   - the list entered here is sent exactly as written;
   - with no list entered, and the automatic switch on, the platform sends the
     words that recur most in the bot's workflow options and intent samples.

   A bot is created with the automatic switch OFF. A bot with nothing stored
   is older than that rule; for it the runtime keeps the list ON, as it
   always did, and the text here says so. The toggle writes an explicit
   on/off, which the API keeps for the bot whatever model it uses later.

   The block is shown for a model whose catalog schema has `keyterms`. The
   toggle does not depend on the catalog listing the switches; the two list
   options (what to include, yes/no words) are drawn from the catalog and
   are left out where it does not describe them. */

import type { ParamSpec, ProviderSettings, ProviderSettingValue } from "@/types/domain";
import { Toggle } from "@/components/ui";
import { ParamField } from "@/components/ProviderParams";
import {
  AUTO_KEYTERM_KEYS, KEYTERMS_AUTO_KEY, KEYTERMS_AUTO_SCOPE_KEY,
  KEYTERMS_AUTO_WHEN_UNSET, KEYTERMS_AUTO_YES_NO_KEY, KEYTERMS_KEY,
} from "@/components/sttKeytermKeys";

export interface AutoKeytermsState {
  /** The automatic switch as the runtime reads it. */
  enabled: boolean;
  /** "unset": nothing stored, the bot is older than the off-by-default rule. */
  source: "explicit" | "unset";
  /** Own key terms entered: the runtime sends those and ignores the switch. */
  manualCount: number;
  /** True when a call would be given the automatic list. */
  inUse: boolean;
}

export function autoKeytermsState(settings: ProviderSettings | undefined): AutoKeytermsState {
  const stored = settings?.[KEYTERMS_AUTO_KEY];
  const explicit = typeof stored === "boolean" ? stored : null;
  const enabled = explicit ?? KEYTERMS_AUTO_WHEN_UNSET;
  const list = settings?.[KEYTERMS_KEY];
  const manualCount = Array.isArray(list) ? list.length : 0;
  return {
    enabled,
    source: explicit === null ? "unset" : "explicit",
    manualCount,
    inUse: enabled && manualCount === 0,
  };
}

/** The bot's automatic key-term switches in `settings`. */
export function pickAutoKeytermSettings(settings: ProviderSettings | undefined): ProviderSettings {
  const out: ProviderSettings = {};
  for (const [key, value] of Object.entries(settings ?? {})) {
    if (AUTO_KEYTERM_KEYS.has(key) && value !== undefined && value !== null) out[key] = value;
  }
  return out;
}

/** `next` (settings rebuilt for another model) with the bot's switches from
    `prev` put back wherever the new model's schema does not describe them.
    Where it does, the rebuilt value stands (it was checked against the
    schema). The switches belong to the bot, so a model change never drops
    them: dropping an "off" is how the automatic list came back unasked. */
export function keepAutoKeytermSettings(
  schema: Record<string, ParamSpec> | undefined,
  prev: ProviderSettings | undefined,
  next: ProviderSettings,
): ProviderSettings {
  const out = { ...next };
  for (const [key, value] of Object.entries(pickAutoKeytermSettings(prev))) {
    if (!schema?.[key]) out[key] = value;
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
  /* Said only for a bot with nothing stored: it explains why the list is
     on although new bots start with it off. */
  const unsetNote = state.source === "unset"
    ? "Never set for this bot. It was created before new bots started with this off, so it stays on until you turn it off."
    : null;

  return (
    <div className="col gap-12" data-testid="stt-keyterms">
      <ParamField
        spec={listSpec} value={settings[KEYTERMS_KEY]}
        onChange={(v) => set(KEYTERMS_KEY, v)}
      />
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
        {unsetNote && (
          <span className="t-sub" style={{ fontSize: 12 }} role="note" data-testid="stt-keyterms-auto-unset">
            {unsetNote}
          </span>
        )}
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
    </div>
  );
}
