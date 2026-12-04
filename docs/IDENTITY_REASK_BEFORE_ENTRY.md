# Re-ask identity before workflow entry

An ambiguous “yes” can qualify a caller for an opening workflow even when the decision model asks the bot to confirm who is speaking. With this setting enabled, a bot can ask its existing opening or identity question once more before it starts the first workflow. It uses the decision already made for that turn. The setting applies to bots running without a collections policy.

The model must return both `ambiguous` and `ask_identity_confirmation`. Three workflow-entry reasons qualify.

| Entry reason | What would start the workflow |
|---|---|
| `affirm_entry_workflow` | The router recognizes an affirmation at the start of the caller’s answer. |
| `llm_affirm_entry_workflow` | The model identifies an affirmative signal without selecting an intent. |
| `llm_intent_workflow` | The model selects an intent configured to start a workflow. |

For an opening question, the caller hears the question again. An entry intent configured to clarify can play its usual entry re-prompt. For a greeting that names the caller, the bot uses its existing identity-confirmation ladder. A clear confirmation can then start the workflow. A second ambiguous answer follows the usual routing rules and can also start it.

The call uses its one re-ask when the route is decided, even if that turn is withdrawn before playback. Both **System Default** and **Recommended** leave the setting off on Browser and Telephony.

## Enable for new calls

1. In Bot Studio, open **Turn Detection** and select **Custom**.
2. Select **Browser** or **Telephony**, then open **Caller Identity**.
3. Turn on **Re-ask identity before workflow entry** and select **Save Changes**. Each transport has its own setting.
