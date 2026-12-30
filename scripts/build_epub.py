#!/usr/bin/env python3
"""
build_epub.py
Universal builder for Persian Textbook / Reading Edition (EPUB3 + companion PDF):
- Uses Pandoc when installed (local CLI/IDE) and automatically falls back to a built-in
  pure-Python EPUB3 packager when Pandoc is unavailable (e.g., Gemini Web sandbox)
- Embeds Vazirmatn & monospace fonts (with automatic system fallback)
- Applies custom RTL and BiDi isolation CSS
- Generates MathML (Pandoc) or clean semantic XHTML5 (pure-Python fallback)
- Exports BOTH EPUB3 and companion Persian RTL PDF by default (disable PDF with --no-pdf)
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_pdf import build_pdf, collect_chapters, load_metadata, resolve_resource_path
from persian_fallback import build_pure_python_epub


def _discover_epub_fonts(fonts_dir: str | None) -> list[str]:
    """Find fonts in fonts_dir, falling back to installed Vazirmatn & DejaVuSansMono fonts."""
    fonts: list[str] = []
    if fonts_dir and os.path.exists(fonts_dir):
        for ext in ("*.ttf", "*.otf", "*.woff2"):
            fonts.extend(sorted(glob.glob(os.path.join(fonts_dir, ext))))
    if fonts:
        return fonts

    fallback_candidates = [
        Path.home() / ".local/share/fonts/migrated/vazirmatn/Vazirmatn-Regular.ttf",
        Path.home() / ".local/share/fonts/migrated/vazirmatn/Vazirmatn-Medium.ttf",
        Path.home() / ".local/share/fonts/migrated/vazirmatn/Vazirmatn-SemiBold.ttf",
        Path.home() / ".local/share/fonts/migrated/vazirmatn/Vazirmatn-Bold.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
        Path("/Library/Fonts/Vazirmatn-Regular.ttf"),
        Path("/Library/Fonts/Vazir.ttf"),
    ]
    if os.name == "nt":
        win_dirs = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        ]
        for wd in win_dirs:
            for fname in (
                "Vazirmatn-Regular.ttf",
                "Vazirmatn-Medium.ttf",
                "Vazirmatn-SemiBold.ttf",
                "Vazirmatn-Bold.ttf",
                "Vazir.ttf",
                "DejaVuSansMono.ttf",
            ):
                fallback_candidates.append(wd / fname)
    return [str(p) for p in fallback_candidates if p.exists()]


def build_textbook(
    input_dir: str,
    output_epub: str,
    metadata_file: str = "epub_config/metadata.yaml",
    css_file: str = "epub_config/custom-rtl.css",
    cover_image: str = "assets/cover/cover_opt.png",
    fonts_dir: str = "assets/fonts",
    epub_engine: str = "auto",
    export_pdf: bool = True,
    pdf_output: str | None = None,
    pdf_engine: str = "auto",
    print_css_file: str = "epub_config/print-pdf.css",
    page_size: str = "a4",
    margins: str | None = None,
    cover_fit: str = "contain",
    include_toc: bool = True,
    toc_depth: int = 3,
    include_title_page: bool = True,
    running_header: bool = True,
    page_numbers: bool = True,
    chrome_path: str | None = None,
) -> bool:
    os.makedirs(os.path.dirname(os.path.abspath(output_epub)), exist_ok=True)

    try:
        chapter_paths, input_base = collect_chapters(input_dir)
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        return False

    if not chapter_paths:
        print(f"Error: No markdown files found in {input_dir}")
        return False

    chapter_files = [str(p) for p in chapter_paths]
    resolved_meta = resolve_resource_path(
        metadata_file, "epub_config/metadata.yaml", "resources/metadata_textbook.yaml"
    )
    resolved_css = resolve_resource_path(
        css_file, "epub_config/custom-rtl.css", "resources/custom-rtl.css"
    )
    discovered_fonts = _discover_epub_fonts(fonts_dir)

    selected_epub_engine = epub_engine.lower().strip()
    if selected_epub_engine == "auto":
        selected_epub_engine = "pandoc" if shutil.which("pandoc") else "pure-python"

    print(f"Compiling {len(chapter_files)} chapter(s) into Textbook EPUB3 (engine={selected_epub_engine})...")
    for f in chapter_files:
        print(f"  + {f}")

    if selected_epub_engine == "pandoc":
        res_paths = list(dict.fromkeys([
            str(Path.cwd()),
            str(input_base),
            str(input_base.parent),
        ]))

        cmd = [
            "pandoc",
            "--from", "markdown+smart+raw_attribute+fenced_code_blocks",
            "--to", "epub3",
            "--output", output_epub,
            "--math-method=mathml",
            "--split-level=1",
            f"--resource-path={os.pathsep.join(res_paths)}",
        ]
        if resolved_meta and resolved_meta.exists():
            cmd.append(f"--metadata-file={resolved_meta}")
        if resolved_css and resolved_css.exists():
            cmd.append(f"--css={resolved_css}")
        if include_toc:
            cmd.extend(["--toc", f"--toc-depth={toc_depth}"])
        if cover_image and os.path.exists(cover_image):
            cmd.append(f"--epub-cover-image={cover_image}")
        for font in discovered_fonts:
            cmd.append(f"--epub-embed-font={font}")
        cmd.extend(chapter_files)

        print("\nRunning Pandoc for EPUB3...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"EPUB build failed:\n{res.stderr}")
            return False
    else:
        meta = load_metadata(resolved_meta)
        cov_path = Path(cover_image).resolve() if (cover_image and os.path.exists(cover_image)) else None
        ok_epub = build_pure_python_epub(
            chapter_paths=chapter_paths,
            output_epub=Path(output_epub).resolve(),
            meta=meta,
            css_path=resolved_css,
            cover_image=cov_path,
            font_paths=[Path(f) for f in discovered_fonts],
            toc_depth=toc_depth,
            search_roots=[input_base, input_base.parent, Path.cwd()],
        )
        if not ok_epub:
            print("Pure-Python EPUB build failed.")
            return False

    size_kb = os.path.getsize(output_epub) / 1024
    print(f"✅ Generated Textbook EPUB: {output_epub} ({size_kb:.1f} KB)")

    if export_pdf:
        target_pdf = pdf_output or str(Path(output_epub).with_suffix(".pdf"))
        print("\nExporting companion Textbook PDF...")
        pdf_ok = build_pdf(
            input_dir=input_dir,
            output_pdf=target_pdf,
            metadata_file=metadata_file,
            css_file=css_file,
            print_css_file=print_css_file,
            cover_image=cover_image,
            fonts_dir=fonts_dir,
            page_size=page_size,
            margins=margins,
            cover_fit=cover_fit,
            include_toc=include_toc,
            toc_depth=toc_depth,
            include_title_page=include_title_page,
            running_header=running_header,
            page_numbers=page_numbers,
            chrome_path=chrome_path,
            engine=pdf_engine,
        )
        if not pdf_ok:
            return False

    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compile Persian Textbook Edition to EPUB3 and companion PDF (Local + Gemini Web)"
    )
    parser.add_argument("--input", default="translated", help="Path to translated markdown chapters (dir or file)")
    parser.add_argument("--output", default="build/book.epub", help="Path to output EPUB3 file")
    parser.add_argument("--engine", choices=["auto", "pandoc", "pure-python"], default="auto", help="EPUB compiler engine (default: auto)")
    parser.add_argument("--pdf-output", "--pdf", dest="pdf_output", default=None, help="Custom path for companion PDF (defaults to --output with .pdf extension)")
    parser.add_argument("--pdf-engine", choices=["auto", "chromium", "weasyprint", "reportlab", "html"], default="auto", help="Companion PDF engine (default: auto)")
    parser.add_argument("--no-pdf", action="store_true", help="Build EPUB3 only and skip companion PDF export")
    parser.add_argument("--metadata", default="epub_config/metadata.yaml", help="Path to metadata.yaml")
    parser.add_argument("--css", default="epub_config/custom-rtl.css", help="Path to custom-rtl.css")
    parser.add_argument("--print-css", default="epub_config/print-pdf.css", help="Path to print-pdf.css for PDF output")
    parser.add_argument("--cover", default="assets/cover/cover_opt.png", help="Path to cover image")
    parser.add_argument("--cover-fit", choices=["contain", "cover"], default="contain", help="PDF cover image fit mode")
    parser.add_argument("--fonts", default="assets/fonts", help="Path to fonts directory")
    parser.add_argument("--page-size", default="a4", help="PDF trim size preset (a4, b5, letter, vaziri, raqei, roghi, 6x9) or CSS size")
    parser.add_argument("--margins", default=None, help="Custom PDF CSS margins e.g. '22mm 20mm 22mm 20mm'")
    parser.add_argument("--toc-depth", type=int, default=3, help="TOC & PDF bookmark heading depth (default: 3)")
    parser.add_argument("--no-toc", action="store_true", help="Omit Table of Contents")
    parser.add_argument("--no-title-page", action="store_true", help="Omit generated Persian title/colophon page in PDF")
    parser.add_argument("--no-running-header", action="store_true", help="Suppress running headers in PDF")
    parser.add_argument("--no-page-numbers", action="store_true", help="Suppress bottom Persian page numbers in PDF")
    parser.add_argument("--chrome", default=None, help="Explicit path to google-chrome/chromium binary")
    args = parser.parse_args()

    success = build_textbook(
        input_dir=args.input,
        output_epub=args.output,
        metadata_file=args.metadata,
        css_file=args.css,
        cover_image=args.cover,
        fonts_dir=args.fonts,
        epub_engine=args.engine,
        export_pdf=not args.no_pdf,
        pdf_output=args.pdf_output,
        pdf_engine=args.pdf_engine,
        print_css_file=args.print_css,
        page_size=args.page_size,
        margins=args.margins,
        cover_fit=args.cover_fit,
        include_toc=not args.no_toc,
        toc_depth=args.toc_depth,
        include_title_page=not args.no_title_page,
        running_header=not args.no_running_header,
        page_numbers=not args.no_page_numbers,
        chrome_path=args.chrome,
    )
    sys.exit(0 if success else 1)
