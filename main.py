import os
import html
import uuid
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageTk

from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.utils import ImageReader

# Imports for LaTeX compilation and template rendering
import subprocess
import shutil
from pathlib import Path
from typing import Optional, Tuple

# pylatexenc with graceful fallback so devs can run without the dependency
try:
    from pylatexenc.latexencode import utf8tolatex
except Exception:
    def utf8tolatex(s, non_ascii_only=False):
        if s is None:
            return ""
        return (s.replace('\\', r'\textbackslash{}')
                 .replace('&', r'\&')
                 .replace('%', r'\%')
                 .replace('$', r'\$')
                 .replace('#', r'\#')
                 .replace('_', r'\_')
                 .replace('{', r'\{')
                 .replace('}', r'\}')
                 .replace('~', r'\textasciitilde{}')
                 .replace('^', r'\textasciicircum{}'))

# =========================
# Developer "Classic" config
# =========================
CLASSIC_WATERMARK_TEXT = "CLASSIC WATERMARK"   # Fixed, user cannot change in Classic mode
CLASSIC_WATERMARK_IS_IMAGE = False             # If True, set CLASSIC_WATERMARK_IMAGE_PATH
CLASSIC_WATERMARK_IMAGE_PATH = None            # e.g., r"C:\path\to\logo.png" if using an image
CLASSIC_TEXT_OPACITY = 0.15
# Slightly smaller default watermark text size (was 64)
CLASSIC_TEXT_FONT_SIZE_A4 = 56                 # Used for A4 (scaled for Letter)
CLASSIC_IMAGE_MAX_WIDTH_IN = 2.0               # Max width for image watermark in inches
CLASSIC_IMAGE_OPACITY = 0.18

# =========================
# Helpers
# =========================

def _tectonic_supports_new_cli(tectonic_path: str) -> bool:
    try:
        out = subprocess.run(
            [tectonic_path, "-X", "compile", "--help"],
            capture_output=True, text=True, check=False
        ).stdout.lower()
        return "--outdir" in out
    except Exception:
        return False

def compile_tex_to_pdf(tex_path: str) -> Tuple[bool, str]:
    """
    Compile .tex to PDF. Prefer tectonic; fall back to pdflatex.
    Returns (ok, path_or_log).
    """
    tex_file = Path(tex_path)
    workdir = tex_file.parent
    outdir = workdir

    tectonic = shutil.which("tectonic")
    pdflatex = shutil.which("pdflatex")

    try:
        if tectonic:
            if _tectonic_supports_new_cli(tectonic):
                cmd = [tectonic, "-X", "compile", "--outdir", str(outdir),
                       "--keep-intermediates", "--keep-logs", str(tex_file)]
            else:
                cmd = [tectonic, "-o", str(outdir), str(tex_file)]
            proc = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True)
        elif pdflatex:
            cmd = [pdflatex, "-interaction=nonstopmode", "-halt-on-error",
                   "-output-directory", str(outdir), str(tex_file)]
            proc = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True)
        else:
            return (False,
                "No LaTeX engine found on PATH.\n"
                "Install Tectonic (recommended) or MiKTeX:\n"
                "  - Windows (choco):   choco install tectonic -y\n"
                "  - macOS (brew):      brew install tectonic\n"
                "  - Or install MiKTeX for pdflatex."
            )

        if proc.returncode != 0:
            return False, (proc.stdout or "") + "\n" + (proc.stderr or "")

        pdf_guess = workdir / (tex_file.stem + ".pdf")
        return (True, str(pdf_guess)) if pdf_guess.exists() else (False, "PDF not found after compile.")
    except Exception as e:
        return False, f"LaTeX compile exception: {e}"

# =========================

def ensure_transparent_png(src_path_or_pil_image, alpha_multiplier=0.18):
    """
    Return a path to a temporary PNG with alpha applied to the image.
    Accepts a filesystem path or a PIL Image.
    """
    if isinstance(src_path_or_pil_image, Image.Image):
        im = src_path_or_pil_image.copy()
    else:
        im = Image.open(src_path_or_pil_image)

    im = im.convert("RGBA")
    r, g, b, a = im.split()
    # Multiply existing alpha by alpha_multiplier
    a = a.point(lambda p: int(p * alpha_multiplier))
    im = Image.merge("RGBA", (r, g, b, a))

    tmpdir = tempfile.gettempdir()
    out_path = os.path.join(tmpdir, f"wm_{uuid.uuid4().hex}.png")
    im.save(out_path, "PNG")
    return out_path

def escape_to_paragraph_text(s):
    """Escape text for ReportLab Paragraph and preserve newlines."""
    return html.escape(s).replace("\n", "<br/>")

def pagesize_from_label(label):
    return A4 if label == "A4" else LETTER

def text_size_for_page(pagesize, base_a4_size):
    """
    Rough heuristic to scale text watermark size across page sizes.
    base_a4_size is used for A4; scaled ~10% for Letter.
    """
    if pagesize == A4:
        return base_a4_size
    else:
        # Letter is a bit wider/shorter; scale slightly
        return int(base_a4_size * 0.95)

# ===============
# ReportLab fonts
# ===============

def _wm_bold_for_base(base_font: str) -> str:
    """
    Map a base font to a reasonable bold name available in ReportLab's standard 14 fonts.
    """
    if base_font in ("Times-Roman", "Times"):
        return "Times-Bold"
    if base_font in ("Courier", "Courier New"):
        return "Courier-Bold"
    # Default Helvetica
    return "Helvetica-Bold"

#===============
# LaTeX build
# =============

def _latex_font_preamble(choice: str) -> str:
    """
    Returns LaTeX preamble lines to switch the main font family.
    Choices:
      - Default (Computer Modern)
      - Times
      - Palatino
      - Helvetica
    """
    if choice == "Times":
        return "\\usepackage{newtxtext}\n"
    if choice == "Palatino":
        return "\\usepackage[sc]{mathpazo}\n"
    if choice == "Helvetica":
        return "\\usepackage[scaled=0.95]{helvet}\n\\renewcommand{\\familydefault}{\\sfdefault}\n"
    return ""  # Default CM

def build_latex_source(template_kind: str, title: str, body: str,
                       pagesize_label: str, watermark_text: Optional[str],
                       font_choice: str, wm_scale: float):
    # Map UI page size to LaTeX geometry
    geom = "a4paper" if pagesize_label == "A4" else "letterpaper"

    title_tex = utf8tolatex(title or "")
    body_tex = utf8tolatex(body or "")

    font_block = _latex_font_preamble(font_choice)

    wm_block = ""
    if watermark_text:
        wm_text_tex = utf8tolatex(watermark_text)
        # Slightly smaller default scale (was 2.0); user-tunable
        wm_block = (
            "\\usepackage{draftwatermark}\n"
            f"\\SetWatermarkText{{{wm_text_tex}}}\n"
            "\\SetWatermarkAngle{45}\n"
            f"\\SetWatermarkScale{{{wm_scale:.2f}}}\n"
            "\\SetWatermarkColor[gray]{0.6}\n"
        )

    if template_kind == "Letter":
        return rf"""\documentclass[11pt]{{letter}}
\usepackage[{geom},margin=1in]{{geometry}}
\usepackage[T1]{{fontenc}}
\usepackage[utf8]{{inputenc}}
\usepackage{{lmodern}}
{font_block}{wm_block}
\begin{{document}}
\begin{{letter}}{{}}
\opening{{}}

\textbf{{{title_tex}}}\\[0.7em]
{body_tex}

\closing{{}}
\end{{letter}}
\end{{document}}
"""

    # Default = Article
    return rf"""\documentclass[11pt]{{article}}
\usepackage[{geom},margin=1in]{{geometry}}
\usepackage[T1]{{fontenc}}
\usepackage[utf8]{{inputenc}}
\usepackage{{lmodern}}
\usepackage{{setspace}}
\usepackage{{microtype}}    % better kerning/justification
\usepackage{{parskip}}      % paragraph spacing instead of indents
{font_block}{wm_block}
\title{{{title_tex}}}
\date{{}}
\begin{{document}}
\maketitle
\onehalfspacing

{body_tex}

\end{{document}}
"""

# =========================
# PDF Builder
# =========================
def build_pdf(
    output_path,
    body_text,
    pagesize=A4,
    watermark_kind="text",  # "text" or "image"
    wm_text="WATERMARK",
    wm_image_path=None,
    image_corner="top_left",  # "top_left" or "bottom_right"
    text_opacity=0.15,
    text_font_size=56,  # slightly smaller default (was 64)
    image_max_width_in=2.0,
    image_opacity=0.18,
    body_font="Helvetica",
    wm_font=None,
):
    """
    Generate a PDF with the user's body_text and a watermark on every page.
    """
    # Prepare styles and story
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName=body_font,
        fontSize=12,
        leading=18,
    )
    story = []
    para_text = escape_to_paragraph_text(body_text)
    story.append(Paragraph(para_text, body_style))

    # Set up watermark drawer
    def draw_watermark(canv, doc):
        width, height = doc.pagesize

        # Draw text watermark
        if watermark_kind == "text":
            canv.saveState()
            # Opacity (best effort): if the PDF engine doesn't support alpha, this is simply ignored.
            try:
                canv.setFillAlpha(text_opacity)
            except Exception:
                pass
            try:
                canv.setStrokeAlpha(text_opacity)
            except Exception:
                pass
            canv.setFillColorRGB(0.5, 0.5, 0.5)

            _wmfont = wm_font or _wm_bold_for_base(body_font)
            canv.setFont(_wmfont, text_font_size)

            canv.translate(width / 2.0, height / 2.0)
            canv.rotate(45)  # fixed as requested
            canv.drawCentredString(0, 0, wm_text)
            canv.restoreState()

        # Draw image watermark
        elif watermark_kind == "image" and wm_image_path and os.path.exists(wm_image_path):
            try:
                # Pre-apply opacity with PIL to ensure cross-platform transparency
                alpha_png = ensure_transparent_png(wm_image_path, alpha_multiplier=image_opacity)
                img = Image.open(alpha_png)
                img_w, img_h = img.size
                max_w_px = int(image_max_width_in * 72)  # points (1 in = 72 pt)
                scale = min(1.0, max_w_px / img_w)
                draw_w = int(img_w * scale)
                draw_h = int(img_h * scale)

                # Choose corner
                margin = 36  # 0.5 inch
                if image_corner == "top_left":
                    x = margin
                    y = height - margin - draw_h
                else:  # bottom_right
                    x = width - margin - draw_w
                    y = margin

                canv.saveState()
                canv.drawImage(ImageReader(alpha_png), x, y, width=draw_w, height=draw_h, mask="auto")
                canv.restoreState()
            except Exception as e:
                # If anything fails, we don't crash the build; just skip image watermark for safety
                print("Image watermark error:", e)

    # Build doc with a frame that flows text across pages, watermark on every page
    doc = BaseDocTemplate(output_path, pagesize=pagesize)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="normal")
    template = PageTemplate(id="watermarked", frames=[frame], onPage=draw_watermark)
    doc.addPageTemplates([template])

    doc.build(story)

# =========================
# Tkinter App
# =========================
class WatermarkApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Watermark")
        self.root.geometry("980x640")
        # Optional: keep controls from collapsing too much
        # self.root.minsize(900, 560)

        # Colors (blue theme)
        self.COLOR_BG = "#e3f2fd"
        self.COLOR_PRIMARY = "#0d47a1"
        self.COLOR_ACCENT = "#1565c0"
        self.COLOR_TEXT = "#0b3c8c"

        self.root.configure(bg=self.COLOR_BG)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=self.COLOR_BG)
        style.configure("TLabel", background=self.COLOR_BG, foreground=self.COLOR_TEXT)
        style.configure("Header.TLabel", background=self.COLOR_PRIMARY, foreground="white", font=("Segoe UI", 14, "bold"))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton",
                  foreground=[("active", "white")],
                  background=[("active", self.COLOR_ACCENT)])

        # Header
        header = tk.Frame(self.root, bg=self.COLOR_PRIMARY, height=56)
        header.pack(fill="x", side="top")
        tk.Label(header, text="Watermark", fg="white", bg=self.COLOR_PRIMARY, font=("Segoe UI", 16, "bold")).pack(side="left", padx=16, pady=10)

        # Page size selector
        ps_frame = ttk.Frame(self.root)
        ps_frame.pack(fill="x", padx=16, pady=(12, 0))
        ttk.Label(ps_frame, text="Page size:").pack(side="left")
        self.page_size_var = tk.StringVar(value="A4")
        self.page_size_combo = ttk.Combobox(ps_frame, textvariable=self.page_size_var, values=["A4", "Letter"], width=10, state="readonly")
        self.page_size_combo.pack(side="left", padx=(8, 0))

        # Notebook (Custom / Classic / Structured)
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=12, pady=12)

        self._build_custom_tab()
        self._build_classic_tab()
        self._build_structured_tab()

    # ---------- Custom Tab ----------
    def _build_custom_tab(self):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text="Custom")

        container = ttk.Frame(tab)
        container.pack(fill="both", expand=True, padx=8, pady=8)

        # Left: Text Input
        left = ttk.Frame(container)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ttk.Label(left, text="Document text:").pack(anchor="w")
        self.custom_text = ScrolledText(left, wrap="word", height=18, font=("Segoe UI", 10))
        self.custom_text.pack(fill="both", expand=True, pady=(4, 8))

        # Right: Options + Save
        right = ttk.Frame(container)
        right.pack(side="left", fill="y")

        ttk.Label(right, text="Watermark type:").pack(anchor="w", pady=(0, 4))
        self.wm_type_var = tk.StringVar(value="text")  # "text" or "image"
        ttk.Radiobutton(right, text="Text (center, 45°)", variable=self.wm_type_var, value="text", command=self._update_wm_controls).pack(anchor="w")
        ttk.Radiobutton(right, text="Image (corners)", variable=self.wm_type_var, value="image", command=self._update_wm_controls).pack(anchor="w")

        # Font picker for ReportLab (body & watermark)
        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=8)
        ttk.Label(right, text="Font (ReportLab):").pack(anchor="w")
        self.custom_font_var = tk.StringVar(value="Helvetica")
        ttk.Combobox(
            right,
            textvariable=self.custom_font_var,
            values=["Helvetica", "Times-Roman", "Courier"],
            state="readonly",
            width=18
        ).pack(anchor="w", pady=(2, 8))

        # Keep the Save button visible (inside the right panel)
        ttk.Button(right, text="Save PDF…", style="Accent.TButton",
                   command=self._save_custom_pdf).pack(fill="x", pady=(8, 12))

        # --- Text WM controls ---
        self.text_group = ttk.LabelFrame(right, text="Text watermark")
        self.text_group.pack(fill="x", pady=(10, 6))
        ttk.Label(self.text_group, text="Text:").pack(anchor="w")
        self.text_wm_entry = ttk.Entry(self.text_group, width=28)
        self.text_wm_entry.insert(0, "CONFIDENTIAL")
        self.text_wm_entry.pack(anchor="w", pady=(2, 6))

        ttk.Label(self.text_group, text="Opacity (0.05–0.40):").pack(anchor="w")
        self.text_opacity = tk.DoubleVar(value=0.15)
        tk.Scale(self.text_group, from_=0.05, to=0.40, resolution=0.01, orient="horizontal",
                 variable=self.text_opacity, length=200).pack(anchor="w", pady=(0, 6))

        # --- Image WM controls ---
        self.image_group = ttk.LabelFrame(right, text="Image watermark")
        self.image_group.pack(fill="x", pady=(6, 6))

        self.wm_image_path = None
        self.preview_image = None

        img_btns = ttk.Frame(self.image_group)
        img_btns.pack(fill="x", pady=(2, 4))
        ttk.Button(img_btns, text="Choose image…", command=self._choose_image).pack(side="left")
        ttk.Label(self.image_group, text="(PNG recommended; transparency supported)").pack(anchor="w")

        self.preview_label = ttk.Label(self.image_group, text="No image selected", anchor="center")
        self.preview_label.pack(fill="x", pady=(4, 6))

        ttk.Label(self.image_group, text="Corner:").pack(anchor="w")
        self.corner_var = tk.StringVar(value="top_left")
        ttk.Radiobutton(self.image_group, text="Top-left", variable=self.corner_var, value="top_left").pack(anchor="w")
        ttk.Radiobutton(self.image_group, text="Bottom-right", variable=self.corner_var, value="bottom_right").pack(anchor="w")

        ttk.Label(self.image_group, text="Max width (inches):").pack(anchor="w", pady=(6, 0))
        self.image_width_in = tk.DoubleVar(value=2.0)
        tk.Scale(self.image_group, from_=1.0, to=4.0, resolution=0.1, orient="horizontal",
                 variable=self.image_width_in, length=200).pack(anchor="w", pady=(0, 6))

        ttk.Label(self.image_group, text="Opacity (0.05–0.50):").pack(anchor="w")
        self.image_opacity = tk.DoubleVar(value=0.18)
        tk.Scale(self.image_group, from_=0.05, to=0.50, resolution=0.01, orient="horizontal",
                 variable=self.image_opacity, length=200).pack(anchor="w", pady=(0, 6))

        # Now that groups exist, apply correct enable/disable state
        self._update_wm_controls()

    def _choose_image(self):
        path = filedialog.askopenfilename(
            title="Choose watermark image",
            filetypes=[("Image files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff"), ("All files", "*.*")]
        )
        if not path:
            return
        self.wm_image_path = path
        # Show a small preview
        try:
            im = Image.open(path)
            im.thumbnail((220, 160))
            self.preview_image = ImageTk.PhotoImage(im)
            self.preview_label.configure(image=self.preview_image, text="")
        except Exception as e:
            self.preview_image = None
            self.preview_label.configure(image="", text=f"Preview unavailable\n({e})")

    def _update_wm_controls(self):
        if self.wm_type_var.get() == "text":
            self.text_group.state(["!disabled"])
            self.image_group.state(["disabled"])
        else:
            self.text_group.state(["disabled"])
            self.image_group.state(["!disabled"])

    def _save_custom_pdf(self):
        content = self.custom_text.get("1.0", "end").strip()
        if not content:
            messagebox.showwarning("Missing text", "Please enter some document text.")
            return

        pagesize = pagesize_from_label(self.page_size_var.get())
        out_path = filedialog.asksaveasfilename(
            title="Save PDF",
            defaultextension=".pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if not out_path:
            return

        try:
            body_font = self.custom_font_var.get()
            if self.wm_type_var.get() == "text":
                wm_text = self.text_wm_entry.get().strip() or "CONFIDENTIAL"
                font_size = text_size_for_page(pagesize, base_a4_size=56)  # smaller default
                build_pdf(
                    out_path,
                    content,
                    pagesize=pagesize,
                    watermark_kind="text",
                    wm_text=wm_text,
                    text_opacity=float(self.text_opacity.get()),
                    text_font_size=font_size,
                    body_font=body_font,
                )
            else:
                if not self.wm_image_path:
                    messagebox.showwarning("Missing image", "Please choose a watermark image.")
                    return
                build_pdf(
                    out_path,
                    content,
                    pagesize=pagesize,
                    watermark_kind="image",
                    wm_image_path=self.wm_image_path,
                    image_corner=self.corner_var.get(),
                    image_max_width_in=float(self.image_width_in.get()),
                    image_opacity=float(self.image_opacity.get()),
                    body_font=body_font,
                )

            messagebox.showinfo("Done", f"Saved:\n{out_path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to create PDF:\n{e}")

    # ---------- Classic Tab ----------
    def _build_classic_tab(self):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text="Classic")

        info = ttk.LabelFrame(tab, text="Fixed watermark (no options)")
        info.pack(fill="x", padx=8, pady=8)
        msg = (
            "Classic mode uses a developer-specified watermark.\n"
            "You can only enter your document text; the watermark cannot be changed."
        )
        ttk.Label(info, text=msg).pack(anchor="w", padx=8, pady=6)

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ttk.Label(left, text="Document text:").pack(anchor="w")
        self.classic_text = ScrolledText(left, wrap="word", height=18, font=("Segoe UI", 10))
        self.classic_text.pack(fill="both", expand=True, pady=(4, 8))

        right = ttk.Frame(body)
        right.pack(side="left", fill="y")

        # A visual hint that options are locked
        locked = ttk.LabelFrame(right, text="Watermark (locked)")
        locked.pack(fill="x")
        ttk.Button(tab, text="Save PDF…", style="Accent.TButton", command=self._save_classic_pdf).pack(anchor="e", padx=8, pady=(4, 8))
        if CLASSIC_WATERMARK_IS_IMAGE and CLASSIC_WATERMARK_IMAGE_PATH:
            ttk.Label(locked, text="Using fixed logo image").pack(anchor="w", padx=6, pady=6)
        else:
            ttk.Label(locked, text=f'Using fixed text: "{CLASSIC_WATERMARK_TEXT}"').pack(anchor="w", padx=6, pady=6)

    # ---------- Structured Tab ----------
    # Save structured PDF
    def _save_structured_pdf(self):
        title = self.ltx_title.get().strip()
        body = self.ltx_body.get("1.0", "end").strip()
        if not body:
            messagebox.showwarning("Missing content", "Please enter a body for the document.")
            return

        pagesize_label = self.page_size_var.get()  # "A4" or "Letter"
        template_kind = self.ltx_template_var.get()
        wm_text = (self.ltx_wm_text.get().strip() or None)
        font_choice = self.ltx_font_var.get()
        wm_scale = float(self.ltx_wm_scale.get())

        out_path = filedialog.asksaveasfilename(
            title="Save PDF",
            defaultextension=".pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if not out_path:
            return

        try:
            # 1) Build LaTeX source (Title + Body → LaTeX)
            tex_src = build_latex_source(
                template_kind=template_kind,
                title=title,
                body=body,
                pagesize_label=pagesize_label,
                watermark_text=wm_text,
                font_choice=font_choice,
                wm_scale=wm_scale,
            )

            # 2) Write temp .tex
            tmpdir = tempfile.mkdtemp(prefix="ltx_")
            tex_path = os.path.join(tmpdir, "doc.tex")
            with open(tex_path, "w", encoding="utf-8") as f:
                f.write(tex_src)

            # 3) Compile to PDF
            ok, result = compile_tex_to_pdf(tex_path)
            if not ok:
                messagebox.showerror("LaTeX error", f"Failed to compile LaTeX:\n{result}")
                return

            # 4) Move PDF to chosen destination
            shutil.move(result, out_path)
            messagebox.showinfo("Done", f"Saved:\n{out_path}")

        except Exception as e:
            messagebox.showerror("Error", f"Failed to create PDF:\n{e}")

    # Structured Tab UI
    def _build_structured_tab(self):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text="Structured (LaTeX)")

        outer = ttk.Frame(tab)
        outer.pack(fill="both", expand=True, padx=8, pady=8)

        # LEFT: Title + Body
        left = ttk.Frame(outer)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ttk.Label(left, text="Title:").pack(anchor="w")
        self.ltx_title = ttk.Entry(left)
        self.ltx_title.pack(fill="x", pady=(2, 8))

        ttk.Label(left, text="Body (plain text; LaTeX-safe conversion applied):").pack(anchor="w")
        self.ltx_body = ScrolledText(left, wrap="word", height=18, font=("Segoe UI", 10))
        self.ltx_body.pack(fill="both", expand=True, pady=(4, 8))

        # RIGHT: Options
        right = ttk.Frame(outer)
        right.pack(side="left", fill="y")

        ttk.Label(right, text="Template:").pack(anchor="w")
        self.ltx_template_var = tk.StringVar(value="Article")
        ttk.Radiobutton(right, text="Article", variable=self.ltx_template_var, value="Article").pack(anchor="w")
        ttk.Radiobutton(right, text="Letter", variable=self.ltx_template_var, value="Letter").pack(anchor="w")

        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=8)

        # Font picker for LaTeX
        ttk.Label(right, text="Font (LaTeX):").pack(anchor="w")
        self.ltx_font_var = tk.StringVar(value="Default (CM)")
        ttk.Combobox(
            right,
            textvariable=self.ltx_font_var,
            values=["Default (CM)", "Times", "Palatino", "Helvetica"],
            state="readonly",
            width=18
        ).pack(anchor="w", pady=(2, 8))

        # Watermark text + scale (LaTeX)
        ttk.Label(right, text="Watermark (text):").pack(anchor="w")
        self.ltx_wm_text = ttk.Entry(right, width=28)
        self.ltx_wm_text.insert(0, "")  # empty means no watermark
        self.ltx_wm_text.pack(anchor="w", pady=(2, 4))

        ttk.Label(right, text="Watermark scale (1.0–2.5):").pack(anchor="w")
        self.ltx_wm_scale = tk.DoubleVar(value=1.60)  # smaller than old 2.0 default
        tk.Scale(
            right, from_=1.0, to=2.5, resolution=0.05, orient="horizontal",
            variable=self.ltx_wm_scale, length=200
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(right, text="(Leave text blank for no watermark)").pack(anchor="w")

        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=8)

        # Save button (kept visible)
        ttk.Button(right, text="Save PDF…", style="Accent.TButton",
                   command=self._save_structured_pdf).pack(fill="x", pady=(8, 12))

    def _save_classic_pdf(self):
        content = self.classic_text.get("1.0", "end").strip()
        if not content:
            messagebox.showwarning("Missing text", "Please enter some document text.")
            return

        pagesize = pagesize_from_label(self.page_size_var.get())
        out_path = filedialog.asksaveasfilename(
            title="Save PDF",
            defaultextension=".pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if not out_path:
            return

        try:
            if CLASSIC_WATERMARK_IS_IMAGE and CLASSIC_WATERMARK_IMAGE_PATH and os.path.exists(CLASSIC_WATERMARK_IMAGE_PATH):
                build_pdf(
                    out_path,
                    content,
                    pagesize=pagesize,
                    watermark_kind="image",
                    wm_image_path=CLASSIC_WATERMARK_IMAGE_PATH,
                    image_corner="bottom_right",
                    image_max_width_in=CLASSIC_IMAGE_MAX_WIDTH_IN,
                    image_opacity=CLASSIC_IMAGE_OPACITY,
                )
            else:
                font_size = text_size_for_page(pagesize, base_a4_size=CLASSIC_TEXT_FONT_SIZE_A4)
                build_pdf(
                    out_path,
                    content,
                    pagesize=pagesize,
                    watermark_kind="text",
                    wm_text=CLASSIC_WATERMARK_TEXT,
                    text_opacity=CLASSIC_TEXT_OPACITY,
                    text_font_size=font_size,
                )

            messagebox.showinfo("Done", f"Saved:\n{out_path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to create PDF:\n{e}")

if __name__ == "__main__":
    root = tk.Tk()
    app = WatermarkApp(root)
    root.mainloop()
