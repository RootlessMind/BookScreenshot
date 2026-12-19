# Contributing to BookScreenshot

Thank you for your interest in contributing to BookScreenshot!

Contributions of all kinds are welcome, including bug reports, feature suggestions, documentation improvements, and code contributions.

## Reporting Bugs

When reporting a bug, please include:

- A clear description of the problem.
- Steps to reproduce the issue.
- Expected and actual behavior.
- Relevant error messages or logs.
- Your Windows and Python versions.

## Suggesting Features

Feature suggestions are welcome. Please explain:

- What the feature should do.
- Why it would be useful.
- How you think it should work.

## Translations

The interface is in English, Spanish, Simplified Chinese, Persian and Arabic. The English text
in the code is the key. Each translation is a plain JSON file in
`src/bookscreenshot/languages/`: `es.json`, `zh.json`, `fa.json` and `ar.json`.

**Fixing a translation:** edit the value in that language's file. Keep every `{placeholder}`
exactly as in the English text. A broken placeholder makes the app fall back to English instead
of crashing.

**Adding or changing a text in the code:** wrap it in `tr("...")` and add the same text to every
language file. A test fails if the files do not hold exactly the same texts and placeholders:

```powershell
py -m pytest tests/test_i18n.py
```

**Adding a language:** create `<code>.json` with all texts, add the code in `i18n.py` (loading,
`set_language`, `tr`, and `is_rtl` for a right-to-left language) and to the language menu in
`gui/app.py`. The packaging already includes every `languages/*.json`.

**Right-to-left text** must be drawn by the app's own widgets (`UiLabel`, `RtlEntry`, `canvas_text`
and others in `gui/rtl_draw.py`). Plain Tk labels and entries put Persian and Arabic words in the
wrong order.

## Development Setup

```powershell
py -m pip install -e ".[dev]"
```
```powershell
py -m ruff check src tests
```
```powershell
py -m pytest
```

## Submitting Code Changes

1. Fork the repository.
2. Create a separate branch for your changes.
3. Make your changes and test them.
4. Keep your code readable and maintainable.
5. Submit a pull request describing your changes.

## Development Guidelines

- Follow the existing project structure and coding conventions.
- Keep features modular where practical.
- Avoid unnecessary dependencies.
- Document new functionality and configuration options.
- Do not commit temporary files, personal settings, or generated output.

Thank you for helping improve BookScreenshot!
