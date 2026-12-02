# Turn assembly replay

Each case owns a fresh selector loop, a real ConversationBrain built with the held-segment unit fixture, and a clock starting at monotonic 1024 seconds and Unix time 1800000000. Input times and timer deadlines in the trace are elapsed milliseconds. The selector rejects blocking waits. Input events at an equal deadline normally follow timer completion. An event with `input_first=True` enters the ready queue before the timer callback.

The driver drains real tasks to quiescence after each input. Provider and generation barriers release only on scripted inputs. The log records method entry, the actual timer and task lifecycle with case-local ordinals, frame forwarding, recorder events and dispatch state. It records pending tasks after application cleanup, then cancels driver-owned work and checks the loop for pending tasks, handles and exceptions.
