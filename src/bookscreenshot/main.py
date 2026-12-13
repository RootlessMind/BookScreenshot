"""Application entry point."""

from __future__ import annotations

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
