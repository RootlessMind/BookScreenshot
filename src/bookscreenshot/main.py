"""Application entry point."""

from __future__ import annotations

import sys

from . import display_version
from .config_manager import ConfigManager
from .logging_manager import configure_logging
from .paths import ensure_app_directories, get_app_paths


def _report_fatal_error(message: str) -> None:
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("BookScreenshot", message)
        root.destroy()
    except Exception:
        pass


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--ocr-worker":
        # the packaged program starts itself to read pages: no window, no logging, no settings
        from .ocr.worker import main as ocr_worker

        sys.exit(ocr_worker(sys.argv[2:]))
    paths = get_app_paths()

    try:
        paths.logs.mkdir(parents=True, exist_ok=True)
        logger = configure_logging(paths)
    except Exception as exc:
        _report_fatal_error(f"Unable to initialize application logging: {exc}")
        return

    logger.info("%s starting", display_version())
    logger.info("Application directory: %s", paths.base)

    try:
        ensure_app_directories(paths)
        ConfigManager(paths).load_settings()

        from .gui.app import run as gui_main

        gui_main()

    except KeyboardInterrupt:
        logger.info("Application interrupted by user")

    except Exception:
        logger.exception("Unhandled application error")
        _report_fatal_error(
            "An unexpected error occurred. See logs/BookScreenshot.log for details."
        )

    finally:
        logger.info("BookScreenshot shutting down")
