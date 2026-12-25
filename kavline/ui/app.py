"""UI orchestration and main Application controller."""
from tkinter import messagebox
from typing import Any, Callable, Optional
from kavline.core.export import export_html_report
from kavline.core.merge import three_way_merge
from kavline.core.worker import TaskWorker, compare_directories_in_background, inspect_documents_in_background, scan_directory_in_background


class KavlineApp:
    def __init__(self, root, on_error: Optional[Callable[[Exception], None]] = None):
        self.root = root
        self.on_error = on_error
        self.active_worker: Optional[TaskWorker] = None
        self.left_path: Optional[str] = None
        self.right_path: Optional[str] = None

    def _dispatch_ui(self, fn: Callable[[], None]) -> None:
        if self.root is not None and hasattr(self.root, "after"):
            self.root.after(0, fn)
        else:
            fn()

    def cancel_active_worker(self) -> None:
        worker = getattr(self, "active_worker", None)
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
    def load_and_compare(
        self,
        callback: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> Optional[TaskWorker]:
        if not self.left_path or not self.right_path:
            return None

        left = self.left_path
        right = self.right_path

        def _compare(_token: Any) -> dict[str, str]:
            return {"left": left, "right": right}

        return self.run_task(
            _compare,
            callback or (lambda _res: None),
            on_error=on_error,
        )


    def start_directory_comparison(
        self,
        left_root: str,
        right_root: str,
        callback: Callable[[Any], None],
        on_error: Optional[Callable[[Exception], None]] = None,
        *,
        follow_symlinks: bool = False,
    ) -> TaskWorker:
        self.cancel_active_worker()
        worker = compare_directories_in_background(
            left_root,
            right_root,
            callback,
            on_error=on_error,
            follow_symlinks=follow_symlinks,
        )
        self.active_worker = worker
        return worker


    def start_document_inspection(
        self,
        paths,
        callback: Callable[[Any], None],
        on_error: Optional[Callable[[Exception], None]] = None,
    ) -> TaskWorker:
        self.cancel_active_worker()
        worker = inspect_documents_in_background(
            paths,
            callback,
            on_error=on_error,
        )
        self.active_worker = worker
        return worker


    def start_directory_scan(
        self,
        root: str,
        callback: Callable[[Any], None],
        on_error: Optional[Callable[[Exception], None]] = None,
        *,
        follow_symlinks: bool = False,
    ) -> TaskWorker:
        self.cancel_active_worker()
        worker = scan_directory_in_background(
            root,
            callback,
            on_error=on_error,
            follow_symlinks=follow_symlinks,
        )
        self.active_worker = worker
        return worker


    def export_report(
        self,
        left_path: str,
        right_path: str,
        left_lines,
        right_lines,
        output_path: str,
        *,
        rtl: bool = False,
        ignore_ws: bool = False,
        ignore_case: bool = False,
        strings=None,
    ):
        return export_html_report(
            left_path,
            right_path,
            left_lines,
            right_lines,
            output_path,
            rtl=rtl,
            ignore_ws=ignore_ws,
            ignore_case=ignore_case,
            strings=strings,
        )


    def merge_three_way(self, base, left, right):
        return three_way_merge(base, left, right)
