import threading
import time
from typing import Callable, Any, Optional

class TaskWorker:
    def __init__(self, task, callback):
        self.task = task
        self.callback = callback
        self.cancel_token = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.error = None

    def _run(self):
        try:
            result = self.task(self.cancel_token)
            if not self.cancel_token.is_set():
                self.callback(result)
        except Exception as e:
            self.error = e

    def start(self):
        self.thread.start()

    def abort(self):
        self.cancel_token.set()

    def join(self, timeout=None):
        self.thread.join(timeout=timeout)
