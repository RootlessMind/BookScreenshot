"""BookScreenshot application package."""

APP_NAME = "BookScreenshot"
__version__ = "1.1.0"
__phase__ = ""  # "RC1" and so on for a release candidate; empty for a final release
RELEASE_DATE = "December 26, 2026"  # the same day as in CHANGELOG.md
DESCRIPTION = "Capture book pages from a reader and turn them into a PDF."
REPO_URL = "https://github.com/RootlessMind/BookScreenshot"
WIKI_URL = REPO_URL + "/wiki"
ISSUES_URL = REPO_URL + "/issues"
RELEASES_URL = REPO_URL + "/releases"
LICENSE_NAME = "MIT License"
COPYRIGHT = "Copyright © 2026 RootlessMind"


def display_version() -> str:
    """Human-readable name, e.g. "BookScreenshot v1.0.0"."""
    return f"{APP_NAME} v{__version__} {__phase__}".strip()


def executable_stem() -> str:
    """File name (without extension) for the packaged executable, e.g. "BookScreenshot-1.0.0-rc1"
    (or "BookScreenshot-1.0.0" for the final release)."""
    phase = f"-{__phase__.lower()}" if __phase__ else ""  # empty for the final release
    return f"{APP_NAME}-{__version__}{phase}".replace(" ", "-")
