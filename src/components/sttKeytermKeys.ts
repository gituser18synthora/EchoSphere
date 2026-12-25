/* Key-term settings of an STT model (Sarvam saaras:v4), by their key in
   `sttSettings`. Kept apart from the control so ProviderParams can read the
   names without importing the control (which itself uses ProviderParams).

   Mirrors shared/providers/stt/sarvam_keyterms.py:
   - `keyterms`              the operator's own list, sent as written;
   - `keyterms_auto`         absent = ON: with no list entered, the platform
                             derives one from the bot's workflow and intents;
   - `keyterms_auto_scope`   absent = "vocabulary"; "names" keeps names only;
   - `keyterms_auto_yes_no`  absent = OFF: the yes/no words. */

export const KEYTERMS_KEY = "keyterms";
export const KEYTERMS_AUTO_KEY = "keyterms_auto";
export const KEYTERMS_AUTO_SCOPE_KEY = "keyterms_auto_scope";
export const KEYTERMS_AUTO_YES_NO_KEY = "keyterms_auto_yes_no";

/** What the runtime does when `keyterms_auto` is not stored. */
export const KEYTERMS_AUTO_DEFAULT = true;

/** The three switches of the automatic list. The platform owns their
    defaults, so they are written only when someone chooses a value: a bot
    that never touched them keeps following the platform default. */
export const AUTO_KEYTERM_KEYS: ReadonlySet<string> = new Set([
  KEYTERMS_AUTO_KEY, KEYTERMS_AUTO_SCOPE_KEY, KEYTERMS_AUTO_YES_NO_KEY,
]);

/** Every key-term setting: the own list and the three switches. */
export const STT_KEYTERM_KEYS: ReadonlySet<string> = new Set([KEYTERMS_KEY, ...AUTO_KEYTERM_KEYS]);
