"""UI orchestration and main Application controller."""
from tkinter import messagebox
from typing import Any, Callable, Optional
from kavline.core.worker import TaskWorker


class KavlineApp:
    def __init__(self, root, on_error: Optional[Callable[[Exception], None]] = None):
        self.root = root
        self.on_error = on_error
        self.active_worker: Optional[TaskWorker] = None

    def _dispatch_ui(self, fn: Callable[[], None]) -> None:
        if self.root is not None and hasattr(self.root, "after"):
            self.root.after(0, fn)
        else:
            fn()

    def cancel_active_worker(self) -> None:
        worker = self.active_worker
        if worker is not None:
            worker.abort()
            self.active_worker = None

    def run_task(
        self,
        task: Callable[[Any], Any],
        callback: Callable[[Any], None],
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> TaskWorker:
        self.cancel_active_worker()
        error_handler = on_error or self.on_error

        def _on_success(result: Any) -> None:
            if self.active_worker is worker:
                self.active_worker = None
            self._dispatch_ui(lambda: callback(result))

        def _on_failure(exc: Exception) -> None:
            if self.active_worker is worker:
                self.active_worker = None

            def _report() -> None:
                if error_handler is not None:
                    error_handler(exc)
                elif self.root is not None:
                    messagebox.showerror("Task Error", str(exc))

            self._dispatch_ui(_report)

        worker = TaskWorker(task=task, callback=_on_success, on_error=_on_failure)
        self.active_worker = worker
        worker.start()
        return worker