# Third-party notices

BookScreenshot is MIT licensed. The Windows release also contains the software below, which keeps
its own license. The full license texts are in the `licenses` folder of the release ZIP.

| Component | License | Source |
|---|---|---|
| Python | PSF License | https://www.python.org |
| Tcl/Tk | Tcl/Tk License | https://www.tcl-lang.org |
| PyInstaller bootloader | GPL 2.0 or later, with an exception for packaged programs | https://github.com/pyinstaller/pyinstaller |
| Pillow | MIT-CMU | https://github.com/python-pillow/Pillow |
| PyAutoGUI | BSD | https://github.com/asweigart/pyautogui |
| PyScreeze | MIT | https://github.com/asweigart/pyscreeze |
| PyTweening | MIT | https://github.com/asweigart/pytweening |
| PyGetWindow | BSD | https://github.com/asweigart/PyGetWindow |
| PyRect | BSD | https://github.com/asweigart/PyRect |
| pynput | LGPL 3.0 | https://github.com/moses-palmer/pynput |
| six | MIT | https://github.com/benjaminp/six |
| img2pdf | LGPL 3.0 or later | https://gitlab.mister-muffin.de/josch/img2pdf |
| pikepdf (includes qpdf) | MPL 2.0 (qpdf: Apache 2.0) | https://github.com/pikepdf/pikepdf |
| lxml | BSD | https://github.com/lxml/lxml |
| packaging | Apache 2.0 or BSD | https://github.com/pypa/packaging |
| pypdf | BSD 3-Clause | https://github.com/py-pdf/pypdf |
| miniaudio (includes the miniaudio C library and its decoders: public domain or MIT No Attribution) | MIT | https://github.com/irmen/pyminiaudio |
| cffi | MIT No Attribution | https://github.com/python-cffi/cffi |
| pycparser | BSD 3-Clause | https://github.com/eliben/pycparser |

The default notification sounds are CC0 (see `sounds/default/LICENSE.txt`).

pynput and img2pdf are under the LGPL. You may replace them with your own versions by changing the
installed package and building the program again as described in [README.md](README.md). The source
of BookScreenshot is public.

## Optional downloads

These are not part of the release. BookScreenshot downloads them only if you accept (OCR module).

| Component | Used for | License |
|---|---|---|
| ketab-ocr | Reading the text of captured pages (OCR module) | [Apache 2.0](https://github.com/iw4p/ketab-ocr/blob/main/LICENSE) |
| ketab-ocr models | Used by ketab-ocr, downloaded from Hugging Face | [see the model page](https://huggingface.co/iw4p/ketab-ocr) |
| NumPy, ONNX Runtime, OpenCV (headless), fontTools, pyclipper, pypdfium2, protobuf, flatbuffers | Needed by ketab-ocr | BSD, MIT, Apache 2.0 and similar; each package carries its own license |
| Vazirmatn | Persian font put inside EPUB files made by the OCR module | [SIL Open Font License 1.1](https://github.com/rastikerdar/vazirmatn/blob/master/OFL.txt) |
