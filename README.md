# BookScreenshot

[![Version](https://img.shields.io/badge/version-1.1.0-blue)](https://github.com/RootlessMind/BookScreenshot/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Capture book pages from a reader app and turn them into a PDF.**

BookScreenshot is a portable Windows app. It turns the pages of a book in your reader, takes a
screenshot of each one and combines them into a PDF. It also works as a general screenshot tool.

## Features

- **Book capture:** automatic page turning (mouse click or arrow key), pauses at chosen pages,
  and resume for stopped or interrupted captures.
- **Reader profiles:** built in for Fidibo, Ketabrah and Taaghche, plus your own, with a visual
  editor for the capture area and click points.
- **Screenshots:** full screen, all monitors, region, window, window content, last region and
  delayed, with global shortcuts and an editor.
- **PDF tools:** make a PDF during capture or from your own images, and add text or image
  watermarks to selected pages.
- **Text reading (OCR):** printed Persian books, with English lines inside them. Reads captured
  pages, picture folders, PDF and e-book files, and writes EPUB, a PDF with selectable text, Word,
  Markdown or HTML. Uses [Ketab OCR](https://github.com/iw4p/ketab-ocr).
- **Your layout:** **Customize** moves and hides cards and single items, **My tab** collects the
  ones you use most, and layout presets save the arrangement. **Settings → Tabs** hides tabs you
  don't need.
- **Formats:** PNG, JPEG and WebP, with an estimate of the size and free space.
- **Languages:** English, Spanish, Simplified Chinese, Persian and Arabic, with a fully mirrored
  layout for the last two. Change the language from the menu at the top of the window.
- **Persian and Arabic:** right-to-left text in names and watermarks.
- **Comfort:** light and dark themes, system tray, optional sounds (WAV, MP3, FLAC, OGG), settings export and import.

## Download and run

1. Download the latest ZIP from the [Releases page](https://github.com/RootlessMind/BookScreenshot/releases).
2. Extract the whole folder to a place you can write to, such as your Desktop or Documents.
3. Run `BookScreenshot-<version>.exe`. Python is not needed.

The program is not code-signed, so Windows SmartScreen may warn you the first time.

**Portable:** settings, logs, captures and screenshots stay in the program's own folder. To move
your settings to a new version, use **Settings → Backup → Export**, then **Import**.

## Quick start

1. Open your book in the reader and go to the first page.
2. In BookScreenshot, choose the reader profile and enter the number of pages.
3. Press **Start capture** and leave the mouse and keyboard alone.

Press **Esc** to stop. A stopped capture can be continued from the **Sessions** tab.

## Requirements and limitations

- Windows 10 or 11.
- [Microsoft Visual C++ Redistributable (x64)](https://aka.ms/vc14/vc_redist.x64.exe). Many
  computers already have it.
- Built-in profiles were measured at 1920 × 1080 (and 1080 × 1920) with 100% scaling. The 2K and
  4K values are calculated from these and have not been tested.
- Arrow-key page turning does not work in Ketabrah and some other readers.
- Reading the text of pages (OCR) needs an optional module, downloaded only when you ask.

## Known issues

- Arabic letters typed into the name boxes or the watermark text are replaced by their Persian
  forms (ي becomes ی and ك becomes ک). Text in the interface is not affected.

## Run from source

Requires Python 3.13 or newer and Git. The commands use Python 3.13; with a newer version, change
`-3.13` to match.

### PowerShell, step by step

Copy and run one command at a time.

```powershell
git clone https://github.com/RootlessMind/BookScreenshot.git
```
```powershell
cd BookScreenshot
```
```powershell
py -3.13 -m venv .venv
```
```powershell
.venv\Scripts\Activate.ps1
```
```powershell
py -m pip install -e ".[dev]"
```
```powershell
py -m bookscreenshot
```

### Command Prompt (CMD), step by step

```bat
git clone https://github.com/RootlessMind/BookScreenshot.git
```
```bat
cd BookScreenshot
```
```bat
py -3.13 -m venv .venv
```
```bat
.venv\Scripts\activate.bat
```
```bat
py -m pip install -e ".[dev]"
```
```bat
py -m bookscreenshot
```

### All in one line

PowerShell:

```powershell
git clone https://github.com/RootlessMind/BookScreenshot.git; if ($?) { cd BookScreenshot; py -3.13 -m venv .venv; .venv\Scripts\python -m pip install -e ".[dev]"; if ($?) { .venv\Scripts\python -m bookscreenshot } }
```

CMD:

```bat
git clone https://github.com/RootlessMind/BookScreenshot.git && cd BookScreenshot && py -3.13 -m venv .venv && .venv\Scripts\python -m pip install -e ".[dev]" && .venv\Scripts\python -m bookscreenshot
```

## Build

First follow **Run from source**, then run these inside the `BookScreenshot` folder. Close the app
if it is still open.

### Step by step (PowerShell or CMD)

```powershell
.venv\Scripts\python -m pip install pyinstaller
```
```powershell
.venv\Scripts\python tools\make_release.py
```

### All in one line

PowerShell:

```powershell
.venv\Scripts\python -m pip install pyinstaller; if ($?) { .venv\Scripts\python tools\make_release.py }
```

CMD:

```bat
.venv\Scripts\python -m pip install pyinstaller && .venv\Scripts\python tools\make_release.py
```

This creates `dist\BookScreenshot-<version>\` and `dist\BookScreenshot-<version>.zip`.

## Roadmap

See [ROADMAP.md](ROADMAP.md) for planned features and optional modules.

## Responsible use

Capture only content you are allowed to copy, and follow the terms of the reader and the rights of
authors and publishers.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). Bundled libraries keep their own licenses; see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
