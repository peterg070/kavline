import threading
from typing import Any, Callable, Optional


class TaskWorker:
    def __init__(
        self,
        task: Callable[[threading.Event], Any],
        callback: Callable[[Any], None],
        on_error: Optional[Callable[[Exception], None]] = None,
    ):
        self.task = task
        self.callback = callback
        self.on_error = on_error
        self.cancel_token = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.error: Optional[Exception] = None
        self.done = threading.Event()

    def _run(self) -> None:
        result: Any = None
        succeeded = False
        try:
            result = self.task(self.cancel_token)
            succeeded = True
        except Exception as exc:
            self.error = exc
        finally:
            self.done.set()

        if self.cancel_token.is_set():
            return

        if succeeded:
            self.callback(result)
        elif self.error is not None and self.on_error is not None:
            self.on_error(self.error)

    def start(self) -> None:
        self.thread.start()

    def abort(self) -> None:
        self.cancel_token.set()

    def join(self, timeout: Optional[float] = None) -> None:
        self.thread.join(timeout=timeout)

    def is_alive(self) -> bool:
        return self.thread.is_alive()