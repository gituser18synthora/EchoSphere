# Scripted reply replay

Run the recorder and the replay tests from the repository root.

```bash
env/bin/python -m tests.golden.reply.record
env/bin/python -m tests.golden.reply.record --check
env/bin/python -m tests.golden.reply.record --entered
env/bin/python -m pytest tests/golden/reply -q
```

Each case builds a fresh `ConversationBrain` with the held-segment unit fixture and schedules one decided reply in its generation slot. Provider delays, playback and client acknowledgements use the assembly virtual loop. The assembly isolation context guards file, network, database and real sleep boundaries. Reply settings provide only `retrieval_min_score` (0.45). Each brain uses a fresh `Random(7)` for naturalness, and its time-context prompt receives the virtual UTC timestamp through the existing `now` parameter.

The LLM peer records the actual request, including the full prompt. Each stream step carries a delay in milliseconds followed by a token or a provider failure. A nonstreamed response and each client notice can also carry a delay. Playback frames enter through the brain's frame dispatcher. The optional entry monitor includes construction, when the brain builds its static prompt.
