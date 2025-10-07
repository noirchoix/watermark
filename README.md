# Watermark PDF App

A simple desktop app (Tkinter) to generate PDFs with text or image watermarks. Includes a **Structured (LaTeX)** mode for cleaner, templated documents with **Title + Body**, optional watermark, and font selection.

---

## Features

* **Custom (ReportLab):**

  * Text or image watermark (45° text watermark by default)
  * Adjustable opacity/size & corner placement (image)
  * **Font picker** (Helvetica, Times, Courier)
* **Classic (ReportLab):**

  * Fixed developer-configured watermark (text or image)
* **Structured (LaTeX):**

  * Title + Body inputs
  * Article/Letter templates
  * **Font picker** (Default/CM, Times, Palatino, Helvetica)
  * Watermark text & scale control (via `draftwatermark`)

---

## Quick Start

```bash
# (Recommended) create venv
python -m venv .venv
. .venv/Scripts/activate  # Windows
source .venv/bin/activate # macOS/Linux

pip install -r requirements.txt  # see Dependencies below
python main.py
```

---

## Dependencies

**Python:** 3.9+

**Pip packages:**

* reportlab
* pillow
* pylatexenc  *(optional; app gracefully falls back if missing)*

Install:

```bash
pip install reportlab pillow pylatexenc
```

**LaTeX engine (for Structured tab):**

* Prefer **Tectonic**

  * Windows (choco): `choco install tectonic -y`
  * macOS (brew): `brew install tectonic`
* Fallback: **pdflatex** (MiKTeX/TeX Live)

The app auto-detects Tectonic and falls back to `pdflatex`.

---

## Usage

1. **Choose Page Size** (A4/Letter) from the header.
2. Pick a tab:

   * **Custom:** paste document text, choose Text/Image watermark, set options, pick **Font**, click **Save PDF…**
   * **Classic:** paste text, click **Save PDF…** (uses developer watermark)
   * **Structured (LaTeX):** enter **Title** and **Body**, choose **Template** & **Font**, optionally set **Watermark text** and **Scale**, then **Save PDF…**

> Tip: Leave LaTeX watermark text blank to disable it.

---

## Config (Classic mode)

Edit constants at the top of `main.py`:

```py
CLASSIC_WATERMARK_TEXT = "CLASSIC WATERMARK"
CLASSIC_WATERMARK_IS_IMAGE = False
CLASSIC_WATERMARK_IMAGE_PATH = None
CLASSIC_TEXT_OPACITY = 0.15
CLASSIC_TEXT_FONT_SIZE_A4 = 56
CLASSIC_IMAGE_MAX_WIDTH_IN = 2.0
CLASSIC_IMAGE_OPACITY = 0.18
```

---

## Notes

* ReportLab text watermark font auto-maps to a bold variant of the selected body font.
* LaTeX mode escapes input via `pylatexenc.utf8tolatex` (with a safe fallback).
* If LaTeX compilation fails, the app shows the engine log to help troubleshoot.

---

## License

MIT 
