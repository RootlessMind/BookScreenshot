"""BookScreenshot application package."""

APP_NAME = "BookScreenshot"
__version__ = "1.0.0"
__phase__ = "RC1"
RELEASE_DATE = "December 12, 2026"  # the same day as in CHANGELOG.md
DESCRIPTION = "Capture book pages from a reader and turn them into a PDF."
REPO_URL = "https://github.com/RootlessMind/BookScreenshot"
ISSUES_URL = REPO_URL + "/issues"
RELEASES_URL = REPO_URL + "/releases"
LICENSE_NAME = "MIT License"
COPYRIGHT = "Copyright © 2026 RootlessMind"


def display_version() -> str:
    """Human-readable name, e.g. "BookScreenshot v1.0.0 RC1"."""
    return f"{APP_NAME} v{__version__} {__phase__}".strip()


def executable_stem() -> str:
    """File name (without extension) for the packaged executable."""
    return f"{APP_NAME}-{__version__}-{__phase__.lower()}".replace(" ", "-")
