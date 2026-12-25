"""UI orchestration and main Application controller."""
import tkinter as tk
from tkinter import ttk, messagebox
from kavline.core.worker import TaskWorker

# We will import the logic from Kavline.py or move it here in chunks.
# Starting with the shell for KavlineApp
class KavlineApp:
    def __init__(self, root):
        self.root = root
