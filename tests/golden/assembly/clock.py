"""Run actual asyncio tasks, handles and cancellation on a manually advanced loop."""
import asyncio
import heapq
import selectors


class NonblockingSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        if timeout != 0:
            raise AssertionError(f"replay tried to block on I/O for {timeout!r}")
        return super().select(0)


class Timer(asyncio.TimerHandle):
    def cancel(self):
        if not self.cancelled() and not self.fired:
            self._loop.note("timer.cancel", self.ordinal)
        super().cancel()


class VirtualLoop(asyncio.SelectorEventLoop):
    origin = 1024.0
    epoch = 1_800_000_000.0

    def __init__(self):
        self.now = self.origin
        self.log = []
        self.tasks = {}
        self.timers = 0
        self.errors = []
        super().__init__(NonblockingSelector())
        self.set_task_factory(self.track_task)
        self.set_exception_handler(lambda loop, context: self.errors.append(context))

    def time(self):
        return self.now

    def wall(self):
        return self.epoch + (self.now - self.origin)

    def note(self, action, *details):
        self.log.append([round((self.now - self.origin) * 1000, 6), action, *details])

    def track_task(self, loop, coro, **kwargs):
        task = asyncio.Task(coro, loop=loop, **kwargs)
        ordinal = len(self.tasks) + 1
        self.tasks[task] = ordinal
        self.note("task.create", ordinal, getattr(coro, "__qualname__", type(coro).__name__))

        def finished(task):
            outcome = "cancelled" if task.cancelled() else "done"
            if not task.cancelled() and task.exception() is not None:
                outcome = type(task.exception()).__name__
            self.note("task.finish", ordinal, outcome)

        task.add_done_callback(finished)
        return task

    def call_at(self, when, callback, *args, context=None):
        self.timers += 1
        ordinal = self.timers

        def fire():
            handle.fired = True
            self.note("timer.fire", ordinal)
            callback(*args)

        handle = Timer(when, fire, (), self, context=context)
        handle.fired = False
        handle.ordinal = ordinal
        handle._scheduled = True
        heapq.heappush(self._scheduled, handle)
        self.note("timer.arm", ordinal, round((when - self.origin) * 1000, 6))
        return handle

    def deadline(self):
        return min((h.when() for h in self._scheduled if not h.cancelled()), default=float("inf"))

    def drain(self):
        for _ in range(1000):
            if not self._ready and self.deadline() > self.now:
                return
            # stop() schedules a single loop iteration, with select(0). All normal
            # task context, timer wakeups and cancellation run inside run_forever.
            self.stop()
            self.run_forever()
        raise AssertionError("ready queue never became idle")

    def advance(self, milliseconds, *, input_first=False):
        target = self.origin + milliseconds / 1000
        if target < self.now:
            raise ValueError("case inputs must be ordered")
        for _ in range(1000):
            deadline = self.deadline()
            if deadline > target or (input_first and deadline == target):
                self.now = target
                return
            self.now = deadline
            self.drain()
        raise AssertionError("too many deadlines before next input")

    def pending(self):
        return [t for t in self.tasks if not t.done()]

    def finish(self):
        # Detached handlers and deliberately suspended input actors belong to the
        # driver once the real cleanup has run. Keep their cancellations observable.
        for task in self.pending():
            self.note("driver.cancel", self.tasks[task])
            task.cancel()
        self.drain()
        if self.pending() or self.deadline() != float("inf") or self.errors:
            raise AssertionError(f"unclean replay: {self.pending()}, {self.errors}")
