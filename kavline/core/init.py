import os
import logging
from typing import Any

from kavline.config import log_path

def init_app_environment() -> None:
    """Initialize logging. Must be called explicitly in main() to avoid side effects on import."""
    lp = log_path()
    try:
        if lp:
            logging.basicConfig(
                filename=lp,
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(message)s",
                encoding="utf-8",
            )
        else:
            logging.basicConfig(level=logging.INFO)
    except Exception:
        logging.basicConfig(level=logging.INFO)
