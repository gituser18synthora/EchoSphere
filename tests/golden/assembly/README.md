# Turn assembly replay

Each case owns a fresh selector loop, a real ConversationBrain built with the held-segment unit fixture, and a clock starting at monotonic 1024 seconds and Unix time 1800000000. Input times and timer deadlines in the trace are elapsed milliseconds. The selector rejects blocking waits. Input events at an equal deadline normally follow timer completion. An event with `input_first=True` enters the ready queue before the timer callback.

The driver drains real tasks to quiescence after each input. Provider and generation barriers release only on scripted inputs. The log records method entry, the actual timer and task lifecycle with case-local ordinals, frame forwarding, recorder events and dispatch state. It records pending tasks after application cleanup, then cancels driver-owned work and checks the loop for pending tasks, handles and exceptions.

Recreate or compare the recording from the repository root:

```sh
env/bin/python -m tests.golden.assembly.record
env/bin/python -m tests.golden.assembly.record --check
env/bin/python -m pytest tests/golden/assembly -q
```

Each JSONL case starts with its name. Each following row gives virtual milliseconds, the operation, and its arguments. Method names come from Python's method-entry monitor. Task labels identify coroutine functions. The task and timer ordinals start over in every case. Dispatch includes the ContextVar audio anchor, endpoint owner, pending flags and recorder/history state. Workflow requests and responses capture that state on opposite sides of the wait. The final two snapshots bracket application cleanup.
