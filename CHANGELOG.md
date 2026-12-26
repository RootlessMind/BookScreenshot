# Changelog

All notable changes to BookScreenshot will be documented here.

This project follows [Semantic Versioning](https://semver.org/).

## [1.1.0] - 2026-12-26

### Added
- OCR tab (optional module, printed Persian books): add PDF files, image folders or a folder of
  books, and they are read one after another. A PDF and pictures of the same book are noticed.
  Choose which files to create (EPUB by default) and which pages stay pictures. The component and
  its models (about 320 MB) are downloaded only if you accept, can be canceled, taken from a folder
  you already have, or removed again.
- Capture and Screenshot can read the text when finished; Capture shows the estimated time and room.
- The packaged program no longer contains any of the OCR module's packages; they are only
  downloaded after you accept.
- The OCR tab also reads the page pictures of CBZ, CBR, MOBI, AZW3, XPS, CHM and DjVu files.
  DjVu needs DjVuLibre, installed by you.
- Books that were read leave the list.
- My tab: move cards from Capture, Screenshot and Settings, or the whole Watermarks, Images → PDF,
  OCR and Sessions pages, to a tab of your own.
- Layout presets: save, choose and delete layouts.
- Settings → Tabs → Customize: move and hide the cards of Capture, Screenshot and Settings, and
  single items inside them, such as one switch or one folder box. Items also move among their
  neighbours in the same card.
- Customize → Move pieces (all tabs): drag single labels and boxes anywhere,
  also into the other cards of the tab. A dropped piece moves to the nearest free place. Start capture, the message line and the
  scroll bar can be moved too, as can whole cards, the tabs, the program's name and line, and
  the top buttons.
- Settings → Tabs: hide any tab; its features and shortcuts keep working. A cog button opens a hidden
  Settings tab, and with one tab left there is no tab bar.
- pypdf and miniaudio are now built in: watermarking an existing PDF and MP3, FLAC and OGG sounds
  work without installing anything.
- Choose… for picture pages also works for a PDF, and the capture free-space warning counts OCR.
- The download window lists the license of every part, with links that open.
- Clearer names for the PDF output and the two options below the file list.
- A searchable PDF is also made from a PDF that already has text. The new text replaces the old;
  those pages become pictures, so the file can be larger and links on them are lost.

## [1.0.0] - 2026-12-19

### Added
- Interface languages: Spanish, Simplified Chinese, Persian and Arabic, chosen from a language
  menu with a globe icon at the top of the window. Persian and Arabic read right to left with a
  mirrored layout. Dialogs, messages, the tray menu and the screenshot countdown are translated
  too. Changing the language rebuilds the window at once and keeps what you typed; it waits while
  a capture, screenshot, PDF or the area editor is active.
- In the Persian interface the built-in reader names show in Persian. Saved names never change.
- Speaker button at the top of the window to mute and unmute sounds.
- Typing or pasting folder and file addresses in the Screenshot folder box, the Images → PDF
  source and PDF folder boxes and the image watermark file box. Quotes from "Copy as path" are
  removed.
- A question before a missing output folder is created, with "Don't show this again" and a
  matching switch in Settings → Capture.
- Output card on the Capture tab can be collapsed and expanded with a button; the window
  shrinks or grows to fit and your last choice is remembered.
- Small copy icon next to the links in About.

### Changed
- Sounds start muted, and the question about sounds at first start is gone. The prompt about
  custom sound files appears only when sounds are on.
- The other tabs are built one at a time right after the window appears, so they no longer
  flicker when first opened.
- The About section is a two-column table.
- In the screenshot editor, the crop rectangle can be dragged from any place on its edges.
- The page selector in the Watermarks tab no longer squeezes the page number box.
- Page-turn keys and hints show arrow symbols (← → ↑ ↓) in every language.

### Fixed
- Right-to-left text: numbers next to Latin text (such as a version number) and pairs of
  brackets are now placed correctly.
- Chinese text shows correctly in all text boxes.
- Clipped text in the side panel of the area editor, and changing the language after closing it.
- A hidden error when a dropdown row was clicked.
- Accent marks (tanween) on Arabic and Persian words with a lam-alef, such as مثلاً, now sit
  over the alef.
- Empty boxes flashing after a language change; the window now appears fully drawn.
- The window shaking and a scroll bar flashing in when the Output card was expanded.

## [1.0.0-rc.1] - 2026-12-12

First release candidate for 1.0.0.

### Added
- Graphical interface with light and dark themes.
- Screenshot tool with several capture modes, an editor, global shortcuts and tray support.
- Watermarks for PDFs and screenshots, with Persian and Arabic support.
- PDF creation from your own images.
- Resume for stopped or interrupted captures.
- Visual editor for reader profiles, and Ketabrah profiles.
- Arrow-key page turning and pauses at several pages.
- WebP format, size estimate and free-space check.
- Optional notification sounds.
- Settings export and import.

### Changed
- The app is now distributed as a portable folder instead of a single executable.
- Built-in reader profiles were measured again.

### Removed
- The console (terminal) interface.

## [0.1.1] - 2026-11-26

### Added
- Added the option to keep or delete captured screenshots when PDF generation is declined.

### Fixed
- Fixed ESC-based backward navigation throughout the supported capture setup workflow.
- Improved focus restoration between the reader application and the console.

## [0.1.0] - 2026-11-25

### Added
- Initial public Alpha release.
- Automated book-page screenshot capture.
- Configurable capture settings, including page count, capture delays, cropping, image format, image quality, and excluded areas.
- Configurable pause intervals during capture operations.
- Batch-based screenshot organization.
- PDF generation from captured screenshots.
- JSON configuration and reusable profiles.
- Application logging.
- Application icon.
- Standalone Windows executable.

### Changed
- Improved application startup and error handling.
- Improved logging initialization and error reporting.

### Notes
- This is an early Alpha release.
- Python 3.13 or newer is required for source installation.
- The standalone Windows executable does not require a separate Python installation.
- If disk space runs out during capture, partial captures may remain and PDF generation may fail.
