#!/usr/bin/env python3
"""
build_audiobook_epub.py
Universal builder for ElevenLabs Reader Audiobook EPUB3 (Local Pandoc + Gemini Web pure-Python):
- Input: translated_tts/*.tts.md (or single .md file)
- Output: build/Audiobook.epub
- Optimized for instant loading and natural narration in the 11 Reader app
- Lightweight, clean semantic paragraphs, no code or math syntax errors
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

from build_pdf import load_metadata, resolve_resource_path
from persian_fallback import build_pure_python_epub


def _collect_tts_files(input_path: str) -> tuple[list[Path], Path]:
    p = Path(input_path)
    if not p.exists():
        raise FileNotFoundError(f"Input path not found: {input_path}")
    if p.is_file():
        return [p.resolve()], p.resolve().parent
    files = sorted(
        f.resolve()
        for f in p.iterdir()
        if f.is_file() and (f.name.endswith(".tts.md") or f.name.endswith(".md"))
    )
    return files, p.resolve()


def build_audiobook(
    input_dir: str,
    output_epub: str,
    metadata_file: str = "epub_config/metadata_tts.yaml",
    css_file: str = "epub_config/custom-rtl.css",
    cover_image: str = "assets/cover/cover_opt.png",
    fonts_dir: str = "assets/fonts",
    engine: str = "auto",
) -> bool:
    os.makedirs(os.path.dirname(os.path.abspath(output_epub)), exist_ok=True)

    try:
        tts_paths, input_base = _collect_tts_files(input_dir)
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        return False

    if not tts_paths:
        print(f"Error: No TTS files found in {input_dir}")
        return False

    resolved_meta = resolve_resource_path(
        metadata_file, "epub_config/metadata_tts.yaml", "resources/metadata_audiobook.yaml"
    )
    resolved_css = resolve_resource_path(
        css_file, "epub_config/custom-rtl.css", "resources/custom-rtl.css"
    )

    selected_engine = engine.lower().strip()
    if selected_engine == "auto":
        selected_engine = "pandoc" if shutil.which("pandoc") else "pure-python"

    print(f"Compiling {len(tts_paths)} chapter(s) into ElevenLabs Audiobook EPUB3 (engine={selected_engine})...")
    for f in tts_paths:
        print(f"  + {f}")

    font_files = (
        sorted(glob.glob(os.path.join(fonts_dir, "Vazirmatn-*.ttf")))
        if (fonts_dir and os.path.exists(fonts_dir))
        else []
    )
    if not font_files and os.name == "nt":
        for wd in (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        ):
            for fname in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "Vazir.ttf"):
                fp = wd / fname
                if fp.exists():
                    font_files.append(str(fp))

    if selected_engine == "pandoc":
        cmd = [
            "pandoc",
            "--from", "markdown+smart+raw_attribute+fenced_code_blocks",
            "--to", "epub3",
            "--output", output_epub,
            "--toc",
            "--toc-depth=2",
            "--split-level=1",
        ]
        if resolved_meta and resolved_meta.exists():
            cmd.append(f"--metadata-file={resolved_meta}")
        if resolved_css and resolved_css.exists():
            cmd.append(f"--css={resolved_css}")
        if cover_image and os.path.exists(cover_image):
            cmd.append(f"--epub-cover-image={cover_image}")
        for font in font_files:
            cmd.append(f"--epub-embed-font={font}")
        cmd.extend(str(p) for p in tts_paths)

        print("\nRunning Pandoc for ElevenLabs Reader Audiobook...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"Audiobook build failed:\n{res.stderr}")
            return False
    else:
        meta = load_metadata(resolved_meta)
        cov_path = Path(cover_image).resolve() if (cover_image and os.path.exists(cover_image)) else None
        ok = build_pure_python_epub(
            chapter_paths=tts_paths,
            output_epub=Path(output_epub).resolve(),
            meta=meta,
            css_path=resolved_css,
            cover_image=cov_path,
            font_paths=[Path(f) for f in font_files],
            toc_depth=2,
            search_roots=[input_base, input_base.parent, Path.cwd()],
        )
        if not ok:
            print("Pure-Python Audiobook EPUB build failed.")
            return False

    size_kb = os.path.getsize(output_epub) / 1024
    print(f"✅ Generated ElevenLabs Audiobook EPUB: {output_epub} ({size_kb:.1f} KB)")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compile ElevenLabs Reader Audiobook EPUB3 (Local + Gemini Web)")
    parser.add_argument("--input", default="translated_tts", help="Path to TTS markdown chapters (dir or file)")
    parser.add_argument("--output", default="build/Audiobook.epub", help="Path to output EPUB3 file")
    parser.add_argument("--engine", choices=["auto", "pandoc", "pure-python"], default="auto", help="EPUB compiler engine (default: auto)")
    parser.add_argument("--metadata", default="epub_config/metadata_tts.yaml", help="Path to metadata_tts.yaml")
    parser.add_argument("--css", default="epub_config/custom-rtl.css", help="Path to custom-rtl.css")
    parser.add_argument("--cover", default="assets/cover/cover_opt.png", help="Path to cover image")
    parser.add_argument("--fonts", default="assets/fonts", help="Path to fonts directory")
    args = parser.parse_args()

    success = build_audiobook(
        args.input,
        args.output,
        args.metadata,
        args.css,
        args.cover,
        args.fonts,
        engine=args.engine,
    )
    sys.exit(0 if success else 1)
