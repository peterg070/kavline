import os
from pathlib import Path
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

def inspect_documents_in_background(
    paths: list[str],
    callback,
    on_error=None,
) -> TaskWorker:
    from kavline.core.encoding import load_document_metadata

    def _task(cancel_token):
        results = []
        for path in paths:
            if cancel_token.is_set():
                break
            results.append(load_document_metadata(path))
        return results

    worker = TaskWorker(task=_task, callback=callback, on_error=on_error)
    worker.start()
    return worker


def scan_directory_in_background(
    root: str,
    callback,
    on_error=None,
    *,
    follow_symlinks: bool = False,
) -> TaskWorker:
    def _task(cancel_token):
        entries: list[str] = []
        stack = [root]
        while stack and not cancel_token.is_set():
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        if cancel_token.is_set():
                            break
                        if entry.is_symlink() and not follow_symlinks:
                            continue
                        if entry.is_dir(follow_symlinks=follow_symlinks):
                            stack.append(entry.path)
                        else:
                            entries.append(entry.path)
            except OSError:
                continue
        return sorted(entries)

    worker = TaskWorker(task=_task, callback=callback, on_error=on_error)
    worker.start()
    return worker


def compare_directories_in_background(
    left_root: str,
    right_root: str,
    callback,
    on_error=None,
    *,
    follow_symlinks: bool = False,
) -> TaskWorker:
    def _collect(root: str, cancel_token) -> set[str]:
        base = Path(root)
        rels: set[str] = set()
        stack = [base]
        while stack and not cancel_token.is_set():
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        if cancel_token.is_set():
                            break
                        if entry.is_symlink() and not follow_symlinks:
                            continue
                        entry_path = Path(entry.path)
                        if entry.is_dir(follow_symlinks=follow_symlinks):
                            stack.append(entry_path)
                        else:
                            rels.add(entry_path.relative_to(base).as_posix())
            except OSError:
                continue
        return rels

    def _task(cancel_token):
        left_files = _collect(left_root, cancel_token)
        if cancel_token.is_set():
            return {"only_left": [], "only_right": [], "common": [], "cancelled": True}
        right_files = _collect(right_root, cancel_token)
        if cancel_token.is_set():
            return {"only_left": [], "only_right": [], "common": [], "cancelled": True}
        return {
            "only_left": sorted(left_files - right_files),
            "only_right": sorted(right_files - left_files),
            "common": sorted(left_files & right_files),
            "cancelled": False,
        }

    worker = TaskWorker(task=_task, callback=callback, on_error=on_error)
    worker.start()
    return worker
