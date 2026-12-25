/* Key-term settings of an STT model (Sarvam saaras:v4), by their key in
   `sttSettings`. Kept apart from the control so ProviderParams can read the
   names without importing the control (which itself uses ProviderParams).

   Mirrors shared/providers/stt/sarvam_keyterms.py:
   - `keyterms`              the operator's own list, sent as written. A
                             parameter of the model: stored only for a model
                             that has key terms;
   - `keyterms_auto`         with no list entered, the platform derives one
                             from the bot's workflow and intents;
   - `keyterms_auto_scope`   absent = "vocabulary"; "names" keeps names only;
   - `keyterms_auto_yes_no`  absent = OFF: the yes/no words.

   The three `keyterms_auto*` switches are the BOT's standing choice, not a
   parameter of a model: the API stores them whatever STT model is selected
   (backend/core/provider_catalog.py), so they stay in the settings when the
   model changes, and do nothing for a model without key terms. */

export const KEYTERMS_KEY = "keyterms";
export const KEYTERMS_AUTO_KEY = "keyterms_auto";
export const KEYTERMS_AUTO_SCOPE_KEY = "keyterms_auto_scope";
export const KEYTERMS_AUTO_YES_NO_KEY = "keyterms_auto_yes_no";

/** What the runtime does for a bot with no stored `keyterms_auto`: ON.
    A bot is created with an explicit `false`, so only a bot that is older
    than that (or was made outside the API) has nothing stored, and it keeps
    the behaviour it always had. */
export const KEYTERMS_AUTO_WHEN_UNSET = true;

/** The three switches of the automatic list: the bot's own choice. Never
    filled in from a model's schema, and never dropped on a model change. */
export const AUTO_KEYTERM_KEYS: ReadonlySet<string> = new Set([
  KEYTERMS_AUTO_KEY, KEYTERMS_AUTO_SCOPE_KEY, KEYTERMS_AUTO_YES_NO_KEY,
]);

/** Every key-term setting: the own list and the three switches. */
export const STT_KEYTERM_KEYS: ReadonlySet<string> = new Set([KEYTERMS_KEY, ...AUTO_KEYTERM_KEYS]);
