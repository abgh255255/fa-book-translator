#!/usr/bin/env python3
"""
build_pdf.py
Multi-engine, publication-grade Persian RTL PDF compiler for fa-book-translator.

Compatible with BOTH local CLI/IDE environments AND offline cloud sandboxes (Gemini Web):
  --engine auto (default) cascades cleanly through the best available engine:
    1. chromium   : Pandoc (or pure-Python MD) -> HTML5 + MathML + print-pdf.css ->
                    2-pass headless Chrome/Playwright + PyMuPDF TOC page numbers,
                    PDF bookmarks, metadata & /ViewerPreferences /Direction /R2L
    2. weasyprint : HTML5 + print-pdf.css -> WeasyPrint (HarfBuzz/Pango) + bookmarks
    3. reportlab  : Pure-Python Persian contextual shaper (ZWNJ + Lam-Alef) + BiDi
                    logical line-wrapper -> ReportLab PDF (zero external binaries;
                    works out of the box inside Gemini Web's Python sandbox!)
    4. html       : Self-contained print-ready RTL HTML5 (for browser Print-to-PDF / Canvas)
"""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from persian_fallback import (
    LATIN_PAREN_RE,
    PERSIAN_DIGITS,
    markdown_to_xhtml,
    shape_for_reportlab,
    to_persian_digits,
)

try:
    from bs4 import BeautifulSoup, NavigableString
except ImportError:
    BeautifulSoup = None
    NavigableString = None

try:
    import yaml
except ImportError:
    yaml = None

try:
    import pymupdf
except ImportError:
    try:
        import fitz as pymupdf
    except ImportError:
        pymupdf = None


# Standard Persian & international book trim sizes:
# key -> (CSS size, default CSS margins, max image height, width_mm, height_mm)
PAGE_PRESETS = {
    "a4": ("210mm 297mm", "23mm 20mm 22mm 20mm", "185mm", 210.0, 297.0),
    "letter": ("8.5in 11in", "22mm 20mm 22mm 20mm", "175mm", 215.9, 279.4),
    "b5": ("176mm 250mm", "19mm 17mm 19mm 17mm", "150mm", 176.0, 250.0),
    "vaziri": ("170mm 240mm", "19mm 16mm 19mm 16mm", "142mm", 170.0, 240.0),  # قطع وزیری
    "raqei": ("148mm 210mm", "18mm 16mm 18mm 16mm", "122mm", 148.0, 210.0),   # قطع رقعی استاندارد
    "roghi": ("145mm 215mm", "16mm 14mm 17mm 14mm", "122mm", 145.0, 215.0),   # قطع رقعی
    "6x9": ("6in 9in", "18mm 15mm 18mm 15mm", "135mm", 152.4, 228.6),         # US Trade Paperback
}

SKIP_BIDI_TAGS = {"code", "pre", "math", "script", "style", "bdi", "svg", "title"}


def css_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
        .strip()
    )


def truncate_text(text: str, max_len: int = 52) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_len:
        return clean
    clipped = clean[: max_len - 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip("،؛:-( ") + "…"


def resolve_resource_path(user_path: str | None, default_user_path: str, bundled_rel: str) -> Path | None:
    """Resolve a user-supplied asset/config path, falling back to the skill's bundled resource."""
    if user_path:
        p = Path(user_path)
        if p.exists():
            return p.resolve()
        if user_path != default_user_path:
            print(f"⚠️  Warning: Specified file not found: {user_path}")

    bundled = SKILL_DIR / bundled_rel
    if bundled.exists():
        return bundled.resolve()
    return None


def collect_chapters(input_path: str) -> tuple[list[Path], Path]:
    """Return sorted markdown files and the base directory for resolving relative assets."""
    p = Path(input_path)
    if not p.exists():
        raise FileNotFoundError(f"Input path not found: {input_path}")

    if p.is_file():
        return [p.resolve()], p.resolve().parent

    files = sorted(
        f.resolve()
        for f in p.iterdir()
        if f.is_file() and (f.name.endswith(".fa.md") or f.name.endswith(".md"))
    )
    return files, p.resolve()


def load_metadata(metadata_path: Path | None) -> dict:
    """Load book metadata from Pandoc YAML metadata file."""
    meta = {
        "title": "",
        "subtitle": "",
        "authors": [],
        "translators": [],
        "publisher": "",
        "description": "",
        "rights": "",
        "language": "fa",
    }
    if not metadata_path or not metadata_path.exists():
        return meta

    raw_text = metadata_path.read_text(encoding="utf-8")
    data = {}
    if yaml is not None:
        try:
            docs = list(yaml.safe_load_all(raw_text))
            for d in docs:
                if isinstance(d, dict):
                    data.update(d)
        except Exception as exc:
            print(f"⚠️  Warning: Could not parse YAML metadata ({exc}); continuing with defaults.")
    else:
        for line in raw_text.splitlines():
            m = re.match(r"^\s*([a-zA-Z0-9_-]+)\s*:\s*[\"']?(.*?)[\"']?\s*$", line)
            if m:
                data[m.group(1)] = m.group(2)

    def _extract_str(val) -> str:
        if isinstance(val, str):
            return val.strip()
        if isinstance(val, dict):
            return str(val.get("text", "")).strip()
        if isinstance(val, list) and val:
            return _extract_str(val[0])
        return ""

    meta["title"] = _extract_str(data.get("title", ""))
    meta["subtitle"] = _extract_str(data.get("subtitle", ""))
    meta["publisher"] = _extract_str(data.get("publisher", ""))
    meta["description"] = _extract_str(data.get("description", ""))
    meta["rights"] = _extract_str(data.get("rights", ""))
    meta["language"] = _extract_str(data.get("language", "fa")) or "fa"

    creators = data.get("creator", [])
    if isinstance(creators, dict):
        creators = [creators]
    if isinstance(creators, list):
        for c in creators:
            if isinstance(c, dict):
                role = str(c.get("role", "author")).lower()
                text = str(c.get("text", "")).strip()
                if text:
                    if role == "translator":
                        meta["translators"].append(text)
                    else:
                        meta["authors"].append(text)
            elif isinstance(c, str) and c.strip():
                meta["authors"].append(c.strip())

    author_field = data.get("author")
    if isinstance(author_field, str) and author_field.strip():
        if author_field.strip() not in meta["authors"]:
            meta["authors"].append(author_field.strip())
    elif isinstance(author_field, list):
        for a in author_field:
            s = _extract_str(a)
            if s and s not in meta["authors"]:
                meta["authors"].append(s)

    contributors = data.get("contributor", [])
    if isinstance(contributors, dict):
        contributors = [contributors]
    if isinstance(contributors, list):
        for c in contributors:
            if isinstance(c, dict):
                role = str(c.get("role", "")).lower()
                text = str(c.get("text", "")).strip()
                if text and role == "translator" and text not in meta["translators"]:
                    meta["translators"].append(text)

    trans_field = data.get("translator")
    if isinstance(trans_field, str) and trans_field.strip():
        if trans_field.strip() not in meta["translators"]:
            meta["translators"].append(trans_field.strip())
    elif isinstance(trans_field, list):
        for t in trans_field:
            s = _extract_str(t)
            if s and s not in meta["translators"]:
                meta["translators"].append(s)

    return meta


def _fc_match_font(pattern: str) -> Path | None:
    if not shutil.which("fc-match"):
        return None
    try:
        res = subprocess.run(
            ["fc-match", "--format=%{file}", pattern],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            candidate = Path(res.stdout.strip())
            if candidate.exists():
                return candidate.resolve()
    except Exception:
        pass
    return None


def _font_format(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".woff2":
        return "woff2"
    if ext == ".woff":
        return "woff"
    if ext == ".otf":
        return "opentype"
    return "truetype"


def build_font_face_css(fonts_dir: str | None) -> str:
    """Resolve Vazirmatn, DejaVuSansMono, and Math fonts into absolute file:// @font-face rules."""
    search_dirs: list[Path] = []
    if fonts_dir and Path(fonts_dir).exists():
        search_dirs.append(Path(fonts_dir).resolve())

    font_candidates = [
        Path.home() / ".local/share/fonts/migrated/vazirmatn",
        Path.home() / ".local/share/fonts/vazirmatn",
        Path.home() / ".local/share/fonts",
        Path("/usr/share/fonts/truetype/vazirmatn"),
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/Library/Fonts"),
        Path.home() / "Library/Fonts",
    ]
    if os.name == "nt":
        font_candidates.extend([
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        ])
    for candidate in font_candidates:
        if candidate.exists():
            search_dirs.append(candidate.resolve())

    def find_font_file(filenames: list[str], fc_pattern: str | None = None, family_hint: str = "") -> Path | None:
        for d in search_dirs:
            for name in filenames:
                p = d / name
                if p.exists():
                    return p.resolve()
        if fc_pattern:
            matched = _fc_match_font(fc_pattern)
            if matched and (not family_hint or family_hint.lower() in matched.name.lower()):
                return matched
        return None

    specs = [
        ("Vazirmatn", "400", "normal", ["Vazirmatn-Regular.ttf", "Vazirmatn-Regular.woff2", "Vazirmatn-RD-Regular.ttf", "Vazir.ttf"], "Vazirmatn:style=Regular", "vazir"),
        ("Vazirmatn", "500", "normal", ["Vazirmatn-Medium.ttf", "Vazirmatn-Medium.woff2", "Vazirmatn-RD-Medium.ttf", "Vazir-Medium.ttf"], "Vazirmatn:style=Medium", "vazir"),
        ("Vazirmatn", "600", "normal", ["Vazirmatn-SemiBold.ttf", "Vazirmatn-SemiBold.woff2", "Vazirmatn-RD-SemiBold.ttf"], "Vazirmatn:style=SemiBold", "vazir"),
        ("Vazirmatn", "700", "normal", ["Vazirmatn-Bold.ttf", "Vazirmatn-Bold.woff2", "Vazirmatn-RD-Bold.ttf", "Vazir-Bold.ttf"], "Vazirmatn:style=Bold", "vazir"),
        ("DejaVuSansMono", "400", "normal", ["DejaVuSansMono.ttf", "DejaVuSansMono.woff2", "consola.ttf"], "DejaVu Sans Mono:style=Book", "dejavusansmono"),
        ("DejaVuSansMono", "700", "normal", ["DejaVuSansMono-Bold.ttf", "DejaVuSansMono-Bold.woff2", "consolab.ttf"], "DejaVu Sans Mono:style=Bold", "dejavusansmono"),
        ("DejaVu Math TeX Gyre", "400", "normal", ["DejaVuMathTeXGyre.ttf"], "DejaVu Math TeX Gyre:style=Regular", "math"),
    ]

    rules = []
    found_vazir = False
    for family, weight, style, names, fc_pat, hint in specs:
        fpath = find_font_file(names, fc_pat, hint)
        if fpath:
            if family == "Vazirmatn":
                found_vazir = True
            rules.append(
                f"@font-face {{\n"
                f"  font-family: '{family}';\n"
                f"  src: url('{fpath.as_uri()}') format('{_font_format(fpath)}');\n"
                f"  font-weight: {weight};\n"
                f"  font-style: {style};\n"
                f"}}"
            )

    if not found_vazir:
        print("⚠️  Warning: Vazirmatn font files not found in --fonts or system paths; falling back to system Persian fonts.")

    return "\n".join(rules)


def detect_pandoc_highlight_flag() -> str:
    try:
        res = subprocess.run(["pandoc", "--help"], capture_output=True, text=True, timeout=5)
        if "--syntax-highlighting=" in res.stdout:
            return "--syntax-highlighting=pygments"
    except Exception:
        pass
    return "--highlight-style=pygments"


def find_chrome_binary(explicit_path: str | None = None) -> str | None:
    if explicit_path:
        if Path(explicit_path).exists():
            return str(Path(explicit_path).resolve())
        found = shutil.which(explicit_path)
        if found:
            return found

    for name in ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"]:
        found = shutil.which(name)
        if found:
            return found

    if os.name == "nt":
        for wp in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ):
            if Path(wp).exists():
                return wp
    elif sys.platform == "darwin":
        for mp in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ):
            if Path(mp).exists():
                return mp
    return None


def _has_playwright() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _has_weasyprint() -> bool:
    try:
        import weasyprint  # noqa: F401
        return True
    except Exception:
        return False


def _has_reportlab() -> bool:
    try:
        import reportlab  # noqa: F401
        return True
    except Exception:
        return False


def select_pdf_engine(requested: str, chrome_path: str | None = None) -> str:
    """Resolve 'auto' to the highest-fidelity PDF engine available in the current environment."""
    req = requested.lower().strip()
    if req != "auto":
        return req

    if find_chrome_binary(chrome_path) or _has_playwright():
        return "chromium"
    if _has_weasyprint():
        return "weasyprint"
    if _has_reportlab():
        return "reportlab"
    return "html"


def render_html_to_pdf_chromium(html_path: Path, pdf_path: Path, chrome_bin: str | None = None) -> None:
    """Render HTML5 with CSS @page rules to PDF using Chromium headless or Playwright."""
    html_uri = html_path.resolve().as_uri()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    if chrome_bin:
        cmd = [
            chrome_bin,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path.resolve()}",
            html_uri,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 0:
            return
        print(f"⚠️  Chrome CLI failed (code {res.returncode}); trying Playwright fallback...\n{res.stderr[:400]}")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Neither google-chrome/chromium nor Playwright is available for the chromium PDF engine."
        ) from exc

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(html_uri, wait_until="networkidle")
        page.pdf(
            path=str(pdf_path.resolve()),
            prefer_css_page_size=True,
            print_background=True,
            display_header_footer=False,
        )
        browser.close()


# ==============================================================================
# HTML5 DOM Helpers (Chromium / WeasyPrint / Print-HTML engines)
# ==============================================================================

def _build_pure_python_raw_html(
    chapter_files: list[Path],
    meta: dict,
    include_toc: bool,
    toc_depth: int,
) -> str:
    """Fallback HTML5 generator when Pandoc is unavailable (e.g., Chromium/WeasyPrint container or HTML mode)."""
    used_slugs: set[str] = set()
    all_headings: list[tuple[int, str, str]] = []
    section_blocks: list[str] = []

    for ch in chapter_files:
        body_xhtml, headings = markdown_to_xhtml(ch.read_text(encoding="utf-8"), used_slugs=used_slugs)
        sec_id = headings[0][2] if headings else ch.stem
        all_headings.extend(headings)
        section_blocks.append(f'<section id="{html_lib.escape(sec_id, quote=True)}" class="level1">\n{body_xhtml}\n</section>')

    toc_html = ""
    if include_toc and all_headings:
        items = [
            f'<li><a href="#{html_lib.escape(slug, quote=True)}">{html_lib.escape(title)}</a></li>'
            for lvl, title, slug in all_headings
            if lvl <= toc_depth
        ]
        toc_html = f'<nav id="TOC" role="doc-toc"><ul>{"".join(items)}</ul></nav>'

    title_escaped = html_lib.escape(meta.get("title") or "کتاب فارسی")
    lang = html_lib.escape(meta.get("language") or "fa")
    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{lang}" dir="rtl">\n'
        f"<head><meta charset=\"utf-8\"/><title>{title_escaped}</title></head>\n"
        f"<body>\n{toc_html}\n{''.join(section_blocks)}\n</body>\n"
        "</html>\n"
    )


def isolate_latin_parentheticals(soup: "BeautifulSoup") -> None:
    """Wrap Persian-preceded pure-ASCII Latin parenthetical phrases in <bdi dir='ltr'>."""
    body = soup.body
    if not body:
        return

    text_nodes = list(body.find_all(string=True))
    for node in text_nodes:
        if not isinstance(node, NavigableString):
            continue
        if any(parent.name in SKIP_BIDI_TAGS for parent in node.parents if parent and parent.name):
            continue
        raw = str(node)
        if "(" not in raw or not LATIN_PAREN_RE.search(raw):
            continue

        parts = []
        last_idx = 0
        changed = False
        for m in LATIN_PAREN_RE.finditer(raw):
            prefix = raw[: m.start()]
            if re.search(r"[A-Za-z0-9]\s*$", prefix):
                continue
            if m.start() > last_idx:
                parts.append(NavigableString(raw[last_idx : m.start()]))
            classes = ["ltr-inline"]
            if len(m.group(0)) <= 28:
                classes.append("nowrap")
            if len(m.group(0)) <= 16:
                classes.append("nowrap-short")
            bdi = soup.new_tag("bdi", attrs={"dir": "ltr", "class": classes})
            bdi.string = m.group(0)
            parts.append(bdi)
            last_idx = m.end()
            changed = True

        if not changed:
            continue
        if last_idx < len(raw):
            parts.append(NavigableString(raw[last_idx:]))

        for part in parts:
            node.insert_before(part)
        node.extract()


def enhance_footnotes(soup: "BeautifulSoup") -> None:
    """Localize footnote numbers to Persian digits and add a Persian heading to section.footnotes."""
    for ref in soup.select("a.footnote-ref"):
        for s in ref.find_all(string=True):
            if isinstance(s, NavigableString):
                s.replace_with(to_persian_digits(str(s)))

    fn_sec = soup.find("section", class_="footnotes")
    if fn_sec:
        if not fn_sec.get("id"):
            fn_sec["id"] = "footnotes"
        if not fn_sec.find("h2", class_="footnotes-title"):
            h2 = soup.new_tag("h2", attrs={"class": "footnotes-title"})
            h2.string = "پانویس‌ها"
            fn_sec.insert(0, h2)


def resolve_html_images(soup: "BeautifulSoup", search_roots: list[Path], inline_data_uri: bool = False) -> None:
    """Rewrite relative <img src='...'> paths into absolute file:// URIs (or data: URIs for portable HTML)."""
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if not src or src.startswith(("http://", "https://", "data:", "file://")):
            continue

        decoded = unquote(src)
        p = Path(decoded)
        candidates = [p] if p.is_absolute() else [root / decoded for root in search_roots]

        for cand in candidates:
            if cand.exists():
                resolved = cand.resolve()
                if inline_data_uri:
                    ext = resolved.suffix.lower()
                    mime = {
                        ".png": "image/png",
                        ".jpg": "image/jpeg",
                        ".jpeg": "image/jpeg",
                        ".svg": "image/svg+xml",
                        ".webp": "image/webp",
                        ".gif": "image/gif",
                    }.get(ext, "application/octet-stream")
                    b64 = base64.b64encode(resolved.read_bytes()).decode("ascii")
                    img["src"] = f"data:{mime};base64,{b64}"
                else:
                    img["src"] = resolved.as_uri()
                break


def build_frontmatter_elements(
    soup: "BeautifulSoup",
    meta: dict,
    cover_image: Path | None,
    cover_fit: str,
    include_title_page: bool,
    inline_data_uri: bool = False,
) -> list:
    """Create Cover Page and Persian Title/Colophon Page DOM nodes."""
    nodes = []

    if cover_image and cover_image.exists():
        cover_sec = soup.new_tag(
            "section",
            attrs={"class": ["pdf-cover-page", f"cover-fit-{cover_fit}"]},
        )
        if inline_data_uri:
            ext = cover_image.suffix.lower()
            mime = "image/png" if ext == ".png" else ("image/jpeg" if ext in (".jpg", ".jpeg") else "image/webp")
            src_uri = f"data:{mime};base64,{base64.b64encode(cover_image.read_bytes()).decode('ascii')}"
        else:
            src_uri = cover_image.resolve().as_uri()
        img = soup.new_tag("img", attrs={"src": src_uri, "alt": "جلد کتاب"})
        cover_sec.append(img)
        nodes.append(cover_sec)

    if include_title_page and (meta["title"] or meta["authors"] or meta["translators"]):
        tp = soup.new_tag("section", attrs={"class": "pdf-title-page"})
        top_block = soup.new_tag("div", attrs={"class": "pdf-title-top"})
        top_block.append(soup.new_tag("div", attrs={"class": "pdf-title-top-rule"}))

        if meta["title"]:
            h = soup.new_tag("div", attrs={"class": "pdf-title-main"})
            h.string = meta["title"]
            top_block.append(h)

        if meta["subtitle"]:
            sub = soup.new_tag("div", attrs={"class": "pdf-title-subtitle"})
            sub.string = meta["subtitle"]
            top_block.append(sub)

        if meta["authors"] or meta["translators"]:
            top_block.append(soup.new_tag("div", attrs={"class": "pdf-title-divider"}))
            credits = soup.new_tag("div", attrs={"class": "pdf-title-credits"})
            if meta["authors"]:
                row = soup.new_tag("div")
                lbl = soup.new_tag("span", attrs={"class": "credit-label"})
                lbl.string = "نویسنده:"
                val = soup.new_tag("span", attrs={"class": "credit-value"})
                val.string = "، ".join(meta["authors"])
                row.append(lbl)
                row.append(val)
                credits.append(row)

            if meta["translators"]:
                row = soup.new_tag("div")
                lbl = soup.new_tag("span", attrs={"class": "credit-label"})
                lbl.string = "ترجمه و تدوین:"
                val = soup.new_tag("span", attrs={"class": "credit-value"})
                val.string = "، ".join(meta["translators"])
                row.append(lbl)
                row.append(val)
                credits.append(row)
            top_block.append(credits)

        if meta["description"]:
            desc = soup.new_tag("div", attrs={"class": "pdf-title-description"})
            desc.string = meta["description"]
            top_block.append(desc)

        tp.append(top_block)

        if meta["publisher"] or meta["rights"]:
            colophon = soup.new_tag("div", attrs={"class": "pdf-title-colophon"})
            if meta["publisher"]:
                p_pub = soup.new_tag("p")
                p_pub.string = meta["publisher"]
                colophon.append(p_pub)
            if meta["rights"]:
                p_rights = soup.new_tag("p")
                p_rights.string = meta["rights"]
                colophon.append(p_rights)
            tp.append(colophon)

        nodes.append(tp)

    return nodes


def enhance_toc(soup: "BeautifulSoup") -> None:
    """Style Pandoc's <nav id='TOC'> with Persian heading, dotted leaders, and page-number spans."""
    toc = soup.find("nav", id="TOC")
    if not toc:
        return

    existing_h = toc.find(["h1", "h2"], recursive=False)
    if existing_h:
        existing_h.name = "h2"
        existing_h["class"] = ["toc-title"]
        existing_h.string = "فهرست مطالب"
    else:
        h2 = soup.new_tag("h2", attrs={"class": "toc-title"})
        h2.string = "فهرست مطالب"
        toc.insert(0, h2)

    for a in toc.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("#"):
            continue
        target_id = unquote(href[1:])
        children = list(a.contents)
        a.clear()

        text_span = soup.new_tag("span", attrs={"class": "toc-text"})
        for ch in children:
            text_span.append(ch)
        leader_span = soup.new_tag("span", attrs={"class": "toc-leader"})
        page_span = soup.new_tag("span", attrs={"class": "toc-page", "data-target": target_id})
        page_span.string = "۰۰"

        a.append(text_span)
        a.append(leader_span)
        a.append(page_span)


def collect_document_headings(soup: "BeautifulSoup", max_depth: int = 3) -> list[tuple[int, str, str]]:
    """Collect (level, text, anchor_id) for PDF sidebar bookmarks."""
    headings: list[tuple[int, str, str]] = []
    tags = [f"h{i}" for i in range(1, max(1, min(max_depth, 6)) + 1)]
    body = soup.body
    if not body:
        return headings

    for h in body.find_all(tags):
        if h.find_parent("nav", id="TOC") or h.find_parent("header", id="title-block-header"):
            continue
        if h.find_parent("section", class_="pdf-title-page"):
            continue

        anchor_id = h.get("id")
        if not anchor_id:
            parent_sec = h.find_parent("section")
            if parent_sec and parent_sec.get("id"):
                anchor_id = parent_sec.get("id")
        if not anchor_id:
            anchor_id = f"pdf-heading-{len(headings) + 1}"
            h["id"] = anchor_id

        level = 1 if "footnotes-title" in (h.get("class") or []) else int(h.name[1])
        title = re.sub(r"\s+", " ", h.get_text()).strip()
        if title:
            headings.append((level, title, anchor_id))

    return headings


def build_chapter_page_rules(soup: "BeautifulSoup", running_header: bool) -> str:
    """Assign each top-level chapter section its own named CSS @page for per-chapter running headers."""
    css_lines: list[str] = []
    body = soup.body
    if not body:
        return ""

    chapter_sections = [
        sec for sec in body.find_all("section", recursive=False)
        if "level1" in (sec.get("class") or [])
    ]

    for idx, sec in enumerate(chapter_sections, 1):
        page_name = f"chap-{idx}"
        sec_cls = f"pdf-chapter-{idx}"
        existing_classes = list(sec.get("class") or [])
        existing_classes.append(sec_cls)
        sec["class"] = existing_classes

        h1 = sec.find("h1")
        chap_title = ""
        if h1:
            raw_title = re.sub(r"\s+", " ", h1.get_text()).strip()
            clean_header = re.sub(r"\s*\([A-Za-z][^)]*\)\s*$", "", raw_title).strip() or raw_title
            chap_title = truncate_text(clean_header, 46)

        css_lines.append(f"section.{sec_cls} {{ page: {page_name}; }}")
        if running_header and chap_title:
            css_lines.append(
                f"@page {page_name} {{\n"
                f"  @top-left {{ content: \"{css_escape(chap_title)}\"; }}\n"
                f"}}"
            )
        else:
            css_lines.append(
                f"@page {page_name} {{\n"
                f"  @top-left {{ content: none; border: none; }}\n"
                f"}}"
            )

    return "\n".join(css_lines)


def tag_short_code_blocks(soup: "BeautifulSoup", max_lines: int = 24) -> None:
    for pre in soup.find_all("pre"):
        line_count = pre.get_text().count("\n") + 1
        if line_count <= max_lines:
            classes = list(pre.get("class") or [])
            if "keep-together" not in classes:
                classes.append("keep-together")
                pre["class"] = classes
            parent = pre.parent
            if parent and parent.name == "div" and "sourceCode" in (parent.get("class") or []):
                pclasses = list(parent.get("class") or [])
                if "keep-together" not in pclasses:
                    pclasses.append("keep-together")
                    parent["class"] = pclasses


def resolve_pdf_anchor_pages(pdf_path: Path) -> dict[str, int]:
    if pymupdf is None:
        return {}

    mapping: dict[str, int] = {}
    doc = pymupdf.open(str(pdf_path))
    try:
        try:
            names = doc.resolve_names() or {}
            for key, info in names.items():
                page_idx = info.get("page")
                if isinstance(page_idx, int) and page_idx >= 0:
                    page_1 = page_idx + 1
                    mapping[key] = page_1
                    mapping[unquote(key)] = page_1
        except Exception:
            pass

        for page in doc:
            for link in page.get_links():
                nd = link.get("nameddest")
                target_page = link.get("page")
                if nd and isinstance(target_page, int) and target_page >= 0:
                    page_1 = target_page + 1
                    mapping[nd] = page_1
                    mapping[unquote(nd)] = page_1
    finally:
        doc.close()

    return mapping


def postprocess_pdf(
    src_pdf: Path,
    dst_pdf: Path,
    meta: dict,
    headings: list[tuple[int, str, str]],
    has_toc: bool,
    toc_page_num: int | None,
    fallback_anchor_pages: dict[str, int] | None = None,
) -> tuple[int, int]:
    """Inject hierarchical PDF bookmarks, metadata, and RTL /ViewerPreferences (/Direction /R2L)."""
    if pymupdf is None:
        shutil.copy2(src_pdf, dst_pdf)
        return (0, 0)

    anchor_pages = resolve_pdf_anchor_pages(src_pdf)
    if fallback_anchor_pages:
        merged = dict(fallback_anchor_pages)
        merged.update(anchor_pages)
        anchor_pages = merged

    doc = pymupdf.open(str(src_pdf))
    try:
        total_pages = len(doc)
        raw_toc: list[list] = []
        if has_toc and toc_page_num:
            raw_toc.append([1, "فهرست مطالب", toc_page_num])

        for level, title, anchor_id in headings:
            page_num = (
                anchor_pages.get(anchor_id)
                or anchor_pages.get(quote(anchor_id))
                or anchor_pages.get(unquote(anchor_id))
            )
            if page_num and 1 <= page_num <= total_pages:
                raw_toc.append([level, title, page_num])

        normalized_toc: list[list] = []
        prev_level = 0
        for lvl, title, pg in raw_toc:
            if not normalized_toc:
                lvl = 1
            elif lvl > prev_level + 1:
                lvl = prev_level + 1
            normalized_toc.append([lvl, title, pg])
            prev_level = lvl

        if normalized_toc:
            doc.set_toc(normalized_toc)

        authors_str = "، ".join(meta["authors"]) if meta["authors"] else ""
        translators_str = "، ".join(meta["translators"]) if meta["translators"] else ""
        author_meta = (
            f"{authors_str} (ترجمه: {translators_str})"
            if (authors_str and translators_str)
            else (authors_str or translators_str)
        )

        doc.set_metadata(
            {
                "title": meta["title"] or dst_pdf.stem,
                "author": author_meta,
                "subject": meta["description"] or "",
                "creator": "persian-book-translator",
                "producer": "persian-book-translator",
            }
        )

        cat_xref = doc.pdf_catalog()
        doc.xref_set_key(cat_xref, "Lang", "(fa-IR)")
        doc.xref_set_key(
            cat_xref,
            "ViewerPreferences",
            "<< /Type /ViewerPreferences /DisplayDocTitle true /Direction /R2L >>",
        )

        dst_pdf.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(dst_pdf), deflate=True, garbage=3)
        return (total_pages, len(normalized_toc))
    finally:
        doc.close()


# ==============================================================================
# Pure-Python ReportLab RTL PDF Engine (Gemini Web Sandbox Compatible!)
# ==============================================================================

def _find_reportlab_ttf(fonts_dir: str | None) -> tuple[Path | None, Path | None, Path | None]:
    """Locate (persian_regular, persian_bold, mono_regular) TTF files for ReportLab."""
    search_dirs: list[Path] = []
    if fonts_dir and Path(fonts_dir).exists():
        search_dirs.append(Path(fonts_dir).resolve())

    rl_dirs = [
        Path.home() / ".local/share/fonts/migrated/vazirmatn",
        Path.home() / ".local/share/fonts/vazirmatn",
        Path.home() / ".local/share/fonts",
        Path("/usr/share/fonts/truetype/vazirmatn"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/freefont"),
        Path("/usr/share/fonts/truetype/liberation"),
        Path("/usr/share/fonts"),
        Path("/Library/Fonts"),
        Path.home() / "Library/Fonts",
    ]
    if os.name == "nt":
        rl_dirs.extend([
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        ])
    for d in rl_dirs:
        if d.exists():
            search_dirs.append(d)

    def find_first(candidates: list[str]) -> Path | None:
        for d in search_dirs:
            for name in candidates:
                p = d / name
                if p.exists():
                    return p.resolve()
        # Recursive fallback for nested Linux /usr/share/fonts layouts
        for name in candidates:
            for root in (Path("/usr/share/fonts"), Path.home() / ".local/share/fonts"):
                if root.exists():
                    found = next(root.rglob(name), None)
                    if found:
                        return found.resolve()
        return None

    reg = find_first([
        "Vazirmatn-Regular.ttf",
        "Vazirmatn-RD-Regular.ttf",
        "Vazir.ttf",
        "NotoNaskhArabic-Regular.ttf",
        "NotoSansArabic-Regular.ttf",
        "Amiri-Regular.ttf",
        "DejaVuSans.ttf",
        "FreeSans.ttf",
        "tahoma.ttf",
        "arial.ttf",
    ])
    bold = find_first([
        "Vazirmatn-Bold.ttf",
        "Vazirmatn-RD-Bold.ttf",
        "Vazir-Bold.ttf",
        "NotoNaskhArabic-Bold.ttf",
        "NotoSansArabic-Bold.ttf",
        "Amiri-Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "FreeSansBold.ttf",
        "tahomabd.ttf",
        "arialbd.ttf",
    ]) or reg
    mono = find_first([
        "DejaVuSansMono.ttf",
        "LiberationMono-Regular.ttf",
        "FreeMono.ttf",
        "consola.ttf",
    ]) or reg
    return reg, bold, mono


def _strip_md_inline(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[\^([^\]]+)\]", lambda m: f" ({to_persian_digits(m.group(1))})", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*\*([^\*]+)\*\*\*", r"\1", text)
    text = re.sub(r"\*\*([^\*]+)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _wrap_rtl_paragraph(
    logical_text: str,
    font_name: str,
    font_size: float,
    max_width_pt: float,
    string_width_fn,
) -> str:
    """
    Word-wrap Persian+English text in LOGICAL reading order first, then apply contextual shaping
    and BiDi visual reordering per wrapped line. Returns ReportLab Paragraph markup (<br/> joined).
    """
    clean = re.sub(r"\s+", " ", logical_text).strip()
    if not clean:
        return ""

    # Keep short parenthetical English phrases intact as single wrap tokens
    tokens: list[str] = []
    pos = 0
    for m in LATIN_PAREN_RE.finditer(clean):
        if m.start() > pos:
            tokens.extend(clean[pos : m.start()].split())
        tokens.append(m.group(0))
        pos = m.end()
    if pos < len(clean):
        tokens.extend(clean[pos:].split())

    lines: list[str] = []
    current: list[str] = []
    for tok in tokens:
        candidate = " ".join(current + [tok])
        shaped_cand = shape_for_reportlab(candidate)
        if not current or string_width_fn(shaped_cand, font_name, font_size) <= max_width_pt:
            current.append(tok)
        else:
            lines.append(" ".join(current))
            current = [tok]
    if current:
        lines.append(" ".join(current))

    visual_lines = [html_lib.escape(shape_for_reportlab(ln)) for ln in lines]
    return "<br/>".join(visual_lines)


def _build_pdf_reportlab(
    chapter_files: list[Path],
    input_base: Path,
    out_pdf_path: Path,
    meta: dict,
    cover_image: Path | None,
    fonts_dir: str | None,
    page_size_key: str,
    include_toc: bool,
    toc_depth: int,
    include_title_page: bool,
    running_header: bool,
    page_numbers: bool,
) -> bool:
    """Pure-Python ReportLab RTL PDF builder (runs inside Gemini Web's locked Python sandbox)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        Image as RLImage,
        NextPageTemplate,
        PageBreak,
        PageTemplate,
        Paragraph,
        Preformatted,
        Spacer,
        Table,
        TableStyle,
    )

    reg_ttf, bold_ttf, mono_ttf = _find_reportlab_ttf(fonts_dir)
    if reg_ttf is None:
        print("Error: No Persian-capable Unicode TTF font (Vazirmatn/Noto/DejaVuSans) found for ReportLab.")
        return False

    font_reg = "PersianReg"
    font_bold = "PersianBold"
    font_mono = "CodeMono"
    pdfmetrics.registerFont(TTFont(font_reg, str(reg_ttf)))
    pdfmetrics.registerFont(TTFont(font_bold, str(bold_ttf or reg_ttf)))
    pdfmetrics.registerFont(TTFont(font_mono, str(mono_ttf or reg_ttf)))
    pdfmetrics.registerFontFamily(font_reg, normal=font_reg, bold=font_bold, italic=font_reg, boldItalic=font_bold)

    if page_size_key in PAGE_PRESETS:
        _css_s, _css_m, _img_h, w_mm, h_mm = PAGE_PRESETS[page_size_key]
    else:
        w_mm, h_mm = 210.0, 297.0

    page_w = w_mm * mm
    page_h = h_mm * mm
    margin_x = (16.0 if w_mm < 185 else 20.0) * mm
    margin_y = (19.0 if h_mm < 260 else 22.0) * mm
    content_w = page_w - 2 * margin_x

    book_title = meta.get("title") or out_pdf_path.stem
    state = {"chapter_header": "", "bookmarks": []}

    class PersianBookDoc(BaseDocTemplate):
        def afterFlowable(self, flowable):
            bk = getattr(flowable, "_pbt_bookmark", None)
            if bk:
                lvl, title, key = bk
                self.canv.bookmarkPage(key)
                self.canv.addOutlineEntry(title, key, level=max(0, lvl - 1), closed=False)
                state["bookmarks"].append((lvl, title, self.page))
                if lvl == 1:
                    clean_h = re.sub(r"\s*\([A-Za-z][^)]*\)\s*$", "", title).strip() or title
                    state["chapter_header"] = truncate_text(clean_h, 46)

    def draw_body_chrome(canvas, doc_obj):
        canvas.saveState()
        if running_header:
            canvas.setFont(font_reg, 8.5)
            canvas.setFillColor(colors.HexColor("#64748b"))
            y_hdr = page_h - margin_y + 6 * mm
            if book_title:
                canvas.drawRightString(page_w - margin_x, y_hdr, shape_for_reportlab(truncate_text(book_title, 48)))
            if state["chapter_header"]:
                canvas.drawString(margin_x, y_hdr, shape_for_reportlab(state["chapter_header"]))
            canvas.setStrokeColor(colors.HexColor("#e2e8f0"))
            canvas.setLineWidth(0.5)
            canvas.line(margin_x, y_hdr - 2.2 * mm, page_w - margin_x, y_hdr - 2.2 * mm)
        if page_numbers:
            canvas.setFont(font_reg, 9)
            canvas.setFillColor(colors.HexColor("#475569"))
            canvas.drawCentredString(page_w / 2.0, margin_y - 10 * mm, to_persian_digits(doc_obj.page))
        canvas.restoreState()

    def draw_plain_chrome(canvas, doc_obj):
        pass

    out_pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = PersianBookDoc(
        str(out_pdf_path),
        pagesize=(page_w, page_h),
        title=book_title,
        author="، ".join(meta.get("authors") or []),
        subject=meta.get("description") or "",
        creator="persian-book-translator (ReportLab)",
    )

    cover_frame = Frame(0, 0, page_w, page_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="cover")
    title_frame = Frame(margin_x, margin_y, content_w, page_h - 2 * margin_y, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="title")
    body_frame = Frame(margin_x, margin_y, content_w, page_h - 2 * margin_y, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="body")
    doc.addPageTemplates([
        PageTemplate(id="cover", frames=[cover_frame], onPage=draw_plain_chrome),
        PageTemplate(id="titlepage", frames=[title_frame], onPage=draw_plain_chrome),
        PageTemplate(id="body", frames=[body_frame], onPageEnd=draw_body_chrome),
    ])

    st_body = ParagraphStyle("BodyFA", fontName=font_reg, fontSize=10.5, leading=19, alignment=TA_RIGHT, textColor=colors.HexColor("#1f2937"), spaceAfter=6)
    st_h1 = ParagraphStyle("H1FA", fontName=font_bold, fontSize=17, leading=26, alignment=TA_RIGHT, textColor=colors.HexColor("#0f172a"), spaceBefore=4, spaceAfter=10)
    st_h2 = ParagraphStyle("H2FA", fontName=font_bold, fontSize=13, leading=21, alignment=TA_RIGHT, textColor=colors.HexColor("#1e293b"), spaceBefore=12, spaceAfter=6)
    st_h3 = ParagraphStyle("H3FA", fontName=font_bold, fontSize=11, leading=18, alignment=TA_RIGHT, textColor=colors.HexColor("#334155"), spaceBefore=9, spaceAfter=4)
    st_center = ParagraphStyle("CenterFA", fontName=font_reg, fontSize=11, leading=19, alignment=TA_CENTER, textColor=colors.HexColor("#334155"), spaceAfter=6)
    st_title = ParagraphStyle("TitleFA", fontName=font_bold, fontSize=21, leading=31, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"), spaceAfter=8)
    st_sub = ParagraphStyle("SubFA", fontName=font_reg, fontSize=12.5, leading=20, alignment=TA_CENTER, textColor=colors.HexColor("#475569"), spaceAfter=12)
    st_quote = ParagraphStyle("QuoteFA", fontName=font_reg, fontSize=10, leading=18, alignment=TA_RIGHT, textColor=colors.HexColor("#1e3a8a"))
    st_code = ParagraphStyle("CodeLTR", fontName=font_mono, fontSize=8.3, leading=12.5, alignment=TA_LEFT, textColor=colors.HexColor("#0f172a"))
    st_math = ParagraphStyle("MathLTR", fontName=font_mono, fontSize=9.5, leading=15, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_cell = ParagraphStyle("CellFA", fontName=font_reg, fontSize=8.8, leading=14.5, alignment=TA_RIGHT, textColor=colors.HexColor("#1f2937"))
    st_cell_hdr = ParagraphStyle("CellHdrFA", fontName=font_bold, fontSize=9, leading=14.5, alignment=TA_RIGHT, textColor=colors.HexColor("#0f172a"))
    st_cap = ParagraphStyle("CapFA", fontName=font_reg, fontSize=9, leading=14, alignment=TA_CENTER, textColor=colors.HexColor("#475569"), spaceBefore=4, spaceAfter=10)

    def make_rtl_p(text: str, style: ParagraphStyle, width_pt: float = content_w) -> Paragraph:
        # Leave small safety margin so ReportLab's Paragraph never triggers a secondary LTR re-wrap
        safe_w = max(40.0, width_pt - 8.0)
        wrapped = _wrap_rtl_paragraph(text, style.fontName, style.fontSize, safe_w, pdfmetrics.stringWidth)
        return Paragraph(wrapped, style)

    story: list = []
    has_front = False

    # 1. Cover page
    if cover_image and cover_image.exists():
        story.append(NextPageTemplate("cover"))
        try:
            img = RLImage(str(cover_image))
            ratio = min(page_w / float(img.imageWidth), page_h / float(img.imageHeight))
            img.drawWidth = img.imageWidth * ratio
            img.drawHeight = img.imageHeight * ratio
            story.append(img)
            has_front = True
        except Exception as exc:
            print(f"⚠️  Warning: Could not embed cover image in ReportLab ({exc}).")

    # 2. Persian Title / Colophon page
    if include_title_page and (meta["title"] or meta["authors"] or meta["translators"]):
        story.append(NextPageTemplate("titlepage"))
        if has_front:
            story.append(PageBreak())
        story.append(Spacer(1, 22 * mm))
        bar = Table([[""]], colWidths=[45 * mm], rowHeights=[2.5])
        bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#3b82f6"))]))
        story.append(bar)
        story.append(Spacer(1, 10 * mm))
        if meta["title"]:
            story.append(make_rtl_p(meta["title"], st_title, content_w))
        if meta["subtitle"]:
            story.append(make_rtl_p(meta["subtitle"], st_sub, content_w))
        story.append(Spacer(1, 6 * mm))
        if meta["authors"]:
            story.append(make_rtl_p(f"نویسنده: {'، '.join(meta['authors'])}", st_center, content_w))
        if meta["translators"]:
            story.append(make_rtl_p(f"ترجمه و تدوین: {'، '.join(meta['translators'])}", st_center, content_w))
        if meta["description"]:
            story.append(Spacer(1, 8 * mm))
            desc_p = make_rtl_p(meta["description"], st_body, content_w - 20 * mm)
            desc_tbl = Table([[desc_p]], colWidths=[content_w - 8 * mm])
            desc_tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#e2e8f0")),
                ("LINEAFTER", (0, 0), (0, -1), 3, colors.HexColor("#3b82f6")),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]))
            story.append(desc_tbl)
        if meta["publisher"] or meta["rights"]:
            story.append(Spacer(1, 18 * mm))
            st_col = ParagraphStyle("ColFA", fontName=font_reg, fontSize=9, leading=15, alignment=TA_CENTER, textColor=colors.HexColor("#64748b"))
            if meta["publisher"]:
                story.append(make_rtl_p(meta["publisher"], st_col, content_w))
            if meta["rights"]:
                story.append(make_rtl_p(meta["rights"], st_col, content_w))
        has_front = True

    # Pre-scan headings for printed TOC (if enabled)
    toc_preview: list[tuple[int, str]] = []
    if include_toc:
        for cf in chapter_files:
            for line in cf.read_text(encoding="utf-8").splitlines():
                m_h = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line.strip())
                if m_h and len(m_h.group(1)) <= toc_depth:
                    toc_preview.append((len(m_h.group(1)), _strip_md_inline(m_h.group(2))))

    # Switch to body page template
    story.append(NextPageTemplate("body"))
    if has_front:
        story.append(PageBreak())

    if include_toc and toc_preview:
        h_toc = make_rtl_p("فهرست مطالب", st_h1, content_w)
        h_toc._pbt_bookmark = (1, "فهرست مطالب", "bm_toc")
        story.append(h_toc)
        for lvl, title in toc_preview:
            indent = (lvl - 1) * 14
            st_item = ParagraphStyle(
                f"TocL{lvl}",
                fontName=font_bold if lvl == 1 else font_reg,
                fontSize=10.5 if lvl == 1 else (9.5 if lvl == 2 else 9.0),
                leading=17,
                alignment=TA_RIGHT,
                rightIndent=indent,
                textColor=colors.HexColor("#0f172a" if lvl == 1 else "#334155"),
                spaceAfter=3,
            )
            story.append(make_rtl_p(title, st_item, content_w - indent))
        story.append(PageBreak())

    # 3. Parse and render chapters
    search_roots = [input_base, input_base.parent, Path.cwd()]
    bm_counter = 0
    all_footnotes: list[tuple[str, str]] = []

    for ch_idx, cf in enumerate(chapter_files):
        if ch_idx > 0:
            story.append(PageBreak())
        lines = cf.read_text(encoding="utf-8").splitlines()
        n = len(lines)
        i = 0
        para_buf: list[str] = []

        def flush_para():
            if not para_buf:
                return
            joined = " ".join(s.strip() for s in para_buf).strip()
            para_buf.clear()
            if not joined:
                return
            m_fig = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", joined)
            if m_fig:
                alt = m_fig.group(1).strip()
                src = unquote(m_fig.group(2).strip())
                p = Path(src)
                cands = [p] if p.is_absolute() else [r / src for r in search_roots]
                img_path = next((c.resolve() for c in cands if c.exists()), None)
                if img_path and img_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif"):
                    try:
                        img = RLImage(str(img_path))
                        max_w = content_w * 0.94
                        max_h = (page_h - 2 * margin_y) * 0.55
                        scale = min(max_w / float(img.imageWidth), max_h / float(img.imageHeight), 1.0)
                        img.drawWidth = img.imageWidth * scale
                        img.drawHeight = img.imageHeight * scale
                        story.append(Spacer(1, 4 * mm))
                        story.append(img)
                    except Exception:
                        pass
                if alt:
                    story.append(make_rtl_p(f"شکل: {alt}", st_cap, content_w))
            else:
                story.append(make_rtl_p(_strip_md_inline(joined), st_body, content_w))

        while i < n:
            line = lines[i]
            stripped = line.strip()

            m_fn = re.match(r"^\[\^([^\]]+)\]:\s*(.+)$", stripped)
            if m_fn:
                flush_para()
                all_footnotes.append((m_fn.group(1), m_fn.group(2).strip()))
                i += 1
                continue

            if not stripped:
                flush_para()
                i += 1
                continue

            # Fenced code block
            if stripped.startswith("```"):
                flush_para()
                i += 1
                code_lines = []
                while i < n and not lines[i].strip().startswith("```"):
                    # Soft-wrap very long LTR code lines for page width
                    raw_l = lines[i]
                    max_chars = int(content_w / 5.3)
                    while len(raw_l) > max_chars:
                        code_lines.append(raw_l[:max_chars])
                        raw_l = "    " + raw_l[max_chars:]
                    code_lines.append(raw_l)
                    i += 1
                if i < n:
                    i += 1
                code_box = Table([[Preformatted("\n".join(code_lines), st_code)]], colWidths=[content_w])
                code_box.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#e2e8f0")),
                    ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#3b82f6")),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]))
                story.append(Spacer(1, 2 * mm))
                story.append(code_box)
                story.append(Spacer(1, 3 * mm))
                continue

            # Display math block $$...$$
            if stripped.startswith("$$"):
                flush_para()
                if stripped.endswith("$$") and len(stripped) > 4:
                    expr = stripped[2:-2].strip()
                    i += 1
                else:
                    parts = [stripped[2:]]
                    i += 1
                    while i < n and not lines[i].strip().endswith("$$"):
                        parts.append(lines[i])
                        i += 1
                    if i < n:
                        parts.append(lines[i].strip()[:-2])
                        i += 1
                    expr = " ".join(p.strip() for p in parts).strip()
                math_tbl = Table([[Paragraph(html_lib.escape(expr), st_math)]], colWidths=[content_w])
                math_tbl.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]))
                story.append(Spacer(1, 2 * mm))
                story.append(math_tbl)
                story.append(Spacer(1, 3 * mm))
                continue

            # Headings
            m_head = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
            if m_head:
                flush_para()
                lvl = len(m_head.group(1))
                plain_h = _strip_md_inline(m_head.group(2))
                style_h = st_h1 if lvl == 1 else (st_h2 if lvl == 2 else st_h3)
                p_h = make_rtl_p(plain_h, style_h, content_w)
                if lvl <= toc_depth:
                    bm_counter += 1
                    p_h._pbt_bookmark = (lvl, plain_h, f"bm_{bm_counter}")
                story.append(p_h)
                if lvl == 1:
                    rule = Table([[""]], colWidths=[content_w], rowHeights=[1.2])
                    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#e2e8f0"))]))
                    story.append(rule)
                    story.append(Spacer(1, 4 * mm))
                i += 1
                continue

            # Blockquote
            if stripped.startswith(">"):
                flush_para()
                bq = []
                while i < n and lines[i].strip().startswith(">"):
                    bq.append(re.sub(r"^>\s?", "", lines[i].strip()))
                    i += 1
                q_p = make_rtl_p(_strip_md_inline(" ".join(bq)), st_quote, content_w - 16)
                q_tbl = Table([[q_p]], colWidths=[content_w])
                q_tbl.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f0f7ff")),
                    ("LINEAFTER", (0, 0), (0, -1), 3, colors.HexColor("#3b82f6")),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ]))
                story.append(Spacer(1, 2 * mm))
                story.append(q_tbl)
                story.append(Spacer(1, 3 * mm))
                continue

            # Pipe Table (reverse column order visually so column 1 sits on the RIGHT!)
            if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:\-\|]+\|?$", lines[i + 1].strip()) and "-" in lines[i + 1]:
                flush_para()
                def _split_row(ln: str) -> list[str]:
                    s = ln.strip().strip("|")
                    return [c.strip() for c in s.split("|")]
                headers = _split_row(line)
                num_cols = max(1, len(headers))
                col_w = content_w / num_cols
                i += 2
                raw_rows = []
                while i < n and "|" in lines[i].strip() and lines[i].strip():
                    raw_rows.append(_split_row(lines[i]))
                    i += 1

                table_data = [
                    [make_rtl_p(_strip_md_inline(h), st_cell_hdr, col_w - 10) for h in reversed(headers)]
                ]
                for row in raw_rows:
                    padded = row + [""] * max(0, num_cols - len(row))
                    table_data.append(
                        [make_rtl_p(_strip_md_inline(c), st_cell, col_w - 10) for c in reversed(padded[:num_cols])]
                    )
                tbl = Table(table_data, colWidths=[col_w] * num_cols, repeatRows=1)
                tbl_style = [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
                for r_idx in range(2, len(table_data), 2):
                    tbl_style.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#f8fafc")))
                tbl.setStyle(TableStyle(tbl_style))
                story.append(Spacer(1, 2 * mm))
                story.append(tbl)
                story.append(Spacer(1, 3 * mm))
                continue

            # Unordered or ordered list
            if re.match(r"^([-*+]|\d+[\.\)])\s+", stripped):
                flush_para()
                is_ord = bool(re.match(r"^\d+[\.\)]\s+", stripped))
                idx_item = 1
                while i < n and re.match(r"^([-*+]|\d+[\.\)])\s+", lines[i].strip()):
                    item_txt = re.sub(r"^([-*+]|\d+[\.\)])\s+", "", lines[i].strip())
                    bullet = f"{to_persian_digits(idx_item)}. " if is_ord else "• "
                    st_li = ParagraphStyle("LiFA", parent=st_body, rightIndent=12, spaceAfter=3)
                    story.append(make_rtl_p(bullet + _strip_md_inline(item_txt), st_li, content_w - 12))
                    idx_item += 1
                    i += 1
                continue

            para_buf.append(line)
            i += 1

        flush_para()

    # Footnotes section at end
    if all_footnotes:
        story.append(PageBreak())
        h_fn = make_rtl_p("پانویس‌ها", st_h1, content_w)
        bm_counter += 1
        h_fn._pbt_bookmark = (1, "پانویس‌ها", f"bm_{bm_counter}")
        story.append(h_fn)
        for idx_fn, (_fid, ftxt) in enumerate(all_footnotes, 1):
            story.append(make_rtl_p(f"{to_persian_digits(idx_fn)}. {_strip_md_inline(ftxt)}", st_body, content_w))

    doc.build(story)

    # Set /Direction /R2L & /Lang (fa-IR) if PyMuPDF is available
    if pymupdf is not None:
        tmp_rl = out_pdf_path.with_suffix(".rl_tmp.pdf")
        shutil.move(str(out_pdf_path), str(tmp_rl))
        d = pymupdf.open(str(tmp_rl))
        try:
            cat_xref = d.pdf_catalog()
            d.xref_set_key(cat_xref, "Lang", "(fa-IR)")
            d.xref_set_key(
                cat_xref,
                "ViewerPreferences",
                "<< /Type /ViewerPreferences /DisplayDocTitle true /Direction /R2L >>",
            )
            total_p = len(d)
            d.save(str(out_pdf_path), deflate=True, garbage=3)
        finally:
            d.close()
            tmp_rl.unlink(missing_ok=True)
    else:
        total_p = 0

    size_kb = out_pdf_path.stat().st_size / 1024
    page_str = f", {total_p} pages" if total_p else ""
    print(f"✅ Generated Textbook PDF (ReportLab RTL): {out_pdf_path} ({size_kb:.1f} KB{page_str}, {len(state['bookmarks'])} bookmarks)")
    return True


# ==============================================================================
# Main Orchestrator
# ==============================================================================

def build_pdf(
    input_dir: str,
    output_pdf: str,
    metadata_file: str | None = "epub_config/metadata.yaml",
    css_file: str | None = "epub_config/custom-rtl.css",
    print_css_file: str | None = "epub_config/print-pdf.css",
    cover_image: str | None = "assets/cover/cover_opt.png",
    fonts_dir: str | None = "assets/fonts",
    page_size: str = "a4",
    margins: str | None = None,
    cover_fit: str = "contain",
    include_toc: bool = True,
    toc_depth: int = 3,
    include_title_page: bool = True,
    running_header: bool = True,
    page_numbers: bool = True,
    keep_html: str | None = None,
    chrome_path: str | None = None,
    engine: str = "auto",
) -> bool:
    """Compile translated Persian Markdown chapters into a publication-grade RTL PDF."""
    try:
        chapter_files, input_base = collect_chapters(input_dir)
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        return False

    if not chapter_files:
        print(f"Error: No markdown files found in {input_dir}")
        return False

    resolved_meta = resolve_resource_path(
        metadata_file, "epub_config/metadata.yaml", "resources/metadata_textbook.yaml"
    )
    resolved_base_css = resolve_resource_path(
        css_file, "epub_config/custom-rtl.css", "resources/custom-rtl.css"
    )
    resolved_print_css = resolve_resource_path(
        print_css_file, "epub_config/print-pdf.css", "resources/print-pdf.css"
    )

    resolved_cover: Path | None = None
    if cover_image and Path(cover_image).exists():
        resolved_cover = Path(cover_image).resolve()

    meta = load_metadata(resolved_meta)
    selected_engine = select_pdf_engine(engine, chrome_path=chrome_path)
    out_pdf_path = Path(output_pdf).resolve()
    out_pdf_path.parent.mkdir(parents=True, exist_ok=True)
    preset_key = page_size.lower().strip()

    print(f"Compiling {len(chapter_files)} chapter(s) into Persian RTL PDF (engine={selected_engine}, size={page_size})...")
    for cf in chapter_files:
        print(f"  + {cf}")

    # Pure-Python ReportLab path (Gemini Web sandbox compatible, zero Chromium/Pandoc needed)
    if selected_engine == "reportlab":
        if not _has_reportlab():
            print("Error: reportlab is not installed.")
            return False
        return _build_pdf_reportlab(
            chapter_files=chapter_files,
            input_base=input_base,
            out_pdf_path=out_pdf_path,
            meta=meta,
            cover_image=resolved_cover,
            fonts_dir=fonts_dir,
            page_size_key=preset_key,
            include_toc=include_toc,
            toc_depth=toc_depth,
            include_title_page=include_title_page,
            running_header=running_header,
            page_numbers=page_numbers,
        )

    # HTML-based engines: chromium, weasyprint, or portable print-ready html
    if BeautifulSoup is None:
        print("⚠️  beautifulsoup4 not installed; falling back to ReportLab or raw HTML...")
        if _has_reportlab():
            return _build_pdf_reportlab(
                chapter_files=chapter_files,
                input_base=input_base,
                out_pdf_path=out_pdf_path,
                meta=meta,
                cover_image=resolved_cover,
                fonts_dir=fonts_dir,
                page_size_key=preset_key,
                include_toc=include_toc,
                toc_depth=toc_depth,
                include_title_page=include_title_page,
                running_header=running_header,
                page_numbers=page_numbers,
            )
        html_out = out_pdf_path.with_suffix(".html")
        html_out.write_text(_build_pure_python_raw_html(chapter_files, meta, include_toc, toc_depth), encoding="utf-8")
        print(f"✅ Generated Print-Ready RTL HTML: {html_out}")
        return True

    if preset_key in PAGE_PRESETS:
        css_page_size, default_margins, max_img_h, _, _ = PAGE_PRESETS[preset_key]
    else:
        css_page_size = page_size.strip()
        default_margins = "22mm 19mm 22mm 19mm"
        max_img_h = "165mm"
    css_margins = margins.strip() if margins else default_margins

    chrome_bin = find_chrome_binary(chrome_path) if selected_engine == "chromium" else None
    inline_imgs = selected_engine == "html"

    with tempfile.TemporaryDirectory(prefix="pbt_pdf_") as tmpdir_str:
        tmpdir = Path(tmpdir_str)
        raw_html = tmpdir / "pandoc_raw.html"
        pass1_html = tmpdir / "pass1.html"
        pass2_html = tmpdir / "pass2.html"
        pass1_pdf = tmpdir / "pass1.pdf"
        pass2_pdf = tmpdir / "pass2.pdf"

        if shutil.which("pandoc"):
            res_paths = list(dict.fromkeys([
                str(Path.cwd()),
                str(input_base),
                str(input_base.parent),
            ]))
            pandoc_cmd = [
                "pandoc",
                "--from", "markdown+smart+raw_attribute+fenced_code_blocks",
                "--to", "html5",
                "--standalone",
                "--section-divs",
                "--mathml",
                detect_pandoc_highlight_flag(),
                f"--resource-path={os.pathsep.join(res_paths)}",
                "--output", str(raw_html),
            ]
            if resolved_meta and resolved_meta.exists():
                pandoc_cmd.append(f"--metadata-file={resolved_meta}")
            if include_toc:
                pandoc_cmd.extend(["--toc", f"--toc-depth={toc_depth}"])
            pandoc_cmd.extend(str(f) for f in chapter_files)

            res = subprocess.run(pandoc_cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print(f"Pandoc HTML5 build failed:\n{res.stderr}")
                return False
            raw_html_text = raw_html.read_text(encoding="utf-8")
        else:
            print("ℹ️  Pandoc not found; using pure-Python Markdown -> HTML5 converter.")
            raw_html_text = _build_pure_python_raw_html(chapter_files, meta, include_toc, toc_depth)

        soup = BeautifulSoup(raw_html_text, "html.parser")
        html_tag = soup.find("html")
        if html_tag:
            html_tag["lang"] = meta["language"] or "fa"
            html_tag["dir"] = "rtl"

        head = soup.head
        if head is None:
            head = soup.new_tag("head")
            html_tag.insert(0, head)

        css_chunks: list[str] = []
        if resolved_base_css and resolved_base_css.exists():
            css_chunks.append(resolved_base_css.read_text(encoding="utf-8"))
        if resolved_print_css and resolved_print_css.exists():
            css_chunks.append(resolved_print_css.read_text(encoding="utf-8"))

        resolve_html_images(soup, [input_base, input_base.parent, Path.cwd()], inline_data_uri=inline_imgs)
        isolate_latin_parentheticals(soup)
        enhance_footnotes(soup)
        tag_short_code_blocks(soup)

        toc_nav = soup.find("nav", id="TOC")
        has_toc = bool(include_toc and toc_nav is not None)
        if has_toc:
            enhance_toc(soup)

        frontmatter_nodes = build_frontmatter_elements(
            soup,
            meta=meta,
            cover_image=resolved_cover,
            cover_fit=cover_fit,
            include_title_page=include_title_page,
            inline_data_uri=inline_imgs,
        )
        if soup.body:
            for idx, node in enumerate(frontmatter_nodes):
                soup.body.insert(idx, node)

        headings = collect_document_headings(soup, max_depth=toc_depth)
        chapter_page_css = build_chapter_page_rules(soup, running_header=running_header)

        book_title_css = css_escape(truncate_text(meta["title"], 52)) if meta["title"] else ""
        top_right_rule = (
            f'content: "{book_title_css}";'
            if (running_header and book_title_css)
            else "content: none; border: none;"
        )
        top_left_base = "" if running_header else "content: none; border: none;"
        bottom_rule = "content: counter(page, persian);" if page_numbers else "content: none;"

        dynamic_css = f"""
/* === Resolved Local Fonts (Override EPUB ../fonts/ relative URLs) === */
{build_font_face_css(fonts_dir)}

/* === Dynamic Page Geometry & Headers === */
@page {{
  size: {css_page_size};
  margin: {css_margins};
  @top-right {{ {top_right_rule} }}
  @top-left {{ {top_left_base} }}
  @bottom-center {{ {bottom_rule} }}
}}
figure img, p img {{
  max-height: {max_img_h};
}}
{chapter_page_css}
"""
        if not running_header:
            dynamic_css += "\n@page toc { @top-left { content: none; border: none; } }\n@page footnotes { @top-left { content: none; border: none; } }\n"
        css_chunks.append(dynamic_css)

        style_tag = soup.new_tag("style")
        style_tag.string = "\n\n".join(css_chunks)
        head.append(style_tag)

        # Portable Print-Ready HTML5 output (no PDF binary needed; open in browser -> Print -> Save as PDF)
        if selected_engine == "html":
            for span in soup.select("nav#TOC span.toc-page"):
                span.string = ""
            html_out = out_pdf_path if out_pdf_path.suffix.lower() == ".html" else out_pdf_path.with_suffix(".html")
            html_out.write_text(str(soup), encoding="utf-8")
            size_kb = html_out.stat().st_size / 1024
            print(f"✅ Generated Print-Ready RTL HTML (open in browser / Canvas -> Save as PDF): {html_out} ({size_kb:.1f} KB)")
            return True

        # WeasyPrint HTML5 -> PDF path
        if selected_engine == "weasyprint":
            import weasyprint  # type: ignore

            for span in soup.select("nav#TOC span.toc-page"):
                span.string = ""
            pass2_html.write_text(str(soup), encoding="utf-8")
            if keep_html:
                shutil.copy2(pass2_html, Path(keep_html).resolve())
            weasyprint.HTML(filename=str(pass2_html)).write_pdf(str(pass2_pdf))
            total_pages, bm_count = postprocess_pdf(
                pass2_pdf,
                out_pdf_path,
                meta=meta,
                headings=headings,
                has_toc=has_toc,
                toc_page_num=None,
            )
            size_kb = out_pdf_path.stat().st_size / 1024
            page_info = f", {total_pages} pages, {bm_count} bookmarks" if total_pages else ""
            print(f"✅ Generated Textbook PDF (WeasyPrint): {out_pdf_path} ({size_kb:.1f} KB{page_info})")
            return True

        # Default Chromium 2-pass PDF path
        probe_div = soup.new_tag("div", attrs={"class": "pdf-bookmark-probes", "aria-hidden": "true"})
        if has_toc:
            a_toc = soup.new_tag("a", href="#TOC")
            a_toc.string = "TOC"
            probe_div.append(a_toc)
        for _lvl, _title, anchor_id in headings:
            a = soup.new_tag("a", href=f"#{anchor_id}")
            a.string = anchor_id
            probe_div.append(a)
        if soup.body:
            soup.body.insert(0, probe_div)

        pass1_html.write_text(str(soup), encoding="utf-8")

        print("Rendering PDF (Pass 1: pagination & anchor resolution)...")
        render_html_to_pdf_chromium(pass1_html, pass1_pdf, chrome_bin=chrome_bin)

        anchor_pages = resolve_pdf_anchor_pages(pass1_pdf)
        toc_page_num = anchor_pages.get("TOC")

        if has_toc and anchor_pages:
            for span in soup.select("nav#TOC span.toc-page"):
                tid = span.get("data-target", "")
                pg = (
                    anchor_pages.get(tid)
                    or anchor_pages.get(quote(tid))
                    or anchor_pages.get(unquote(tid))
                )
                span.string = to_persian_digits(pg) if pg else ""

        probe_div.decompose()
        pass2_html.write_text(str(soup), encoding="utf-8")
        print("Rendering PDF (Pass 2: final layout & Persian TOC page numbers)...")
        render_html_to_pdf_chromium(pass2_html, pass2_pdf, chrome_bin=chrome_bin)

        if keep_html:
            kh_path = Path(keep_html).resolve()
            kh_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pass2_html, kh_path)
            print(f"📄 Saved intermediate HTML: {kh_path}")

        total_pages, bm_count = postprocess_pdf(
            pass2_pdf,
            out_pdf_path,
            meta=meta,
            headings=headings,
            has_toc=has_toc,
            toc_page_num=toc_page_num,
            fallback_anchor_pages=anchor_pages,
        )

    size_kb = out_pdf_path.stat().st_size / 1024
    page_info = f", {total_pages} pages, {bm_count} bookmarks" if total_pages else ""
    print(f"✅ Generated Textbook PDF: {out_pdf_path} ({size_kb:.1f} KB{page_info})")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile Persian Textbook PDF (Local Chromium/Pandoc + Gemini Web ReportLab/WeasyPrint/HTML)"
    )
    parser.add_argument("--input", default="translated", help="Directory of translated .fa.md/.md chapters or a single .md file")
    parser.add_argument("--output", default="build/book.pdf", help="Path to output PDF file")
    parser.add_argument("--engine", choices=["auto", "chromium", "weasyprint", "reportlab", "html"], default="auto", help="PDF rendering backend (default: auto)")
    parser.add_argument("--metadata", default="epub_config/metadata.yaml", help="Path to metadata.yaml")
    parser.add_argument("--css", default="epub_config/custom-rtl.css", help="Path to base custom-rtl.css")
    parser.add_argument("--print-css", default="epub_config/print-pdf.css", help="Path to print-pdf.css")
    parser.add_argument("--cover", default="assets/cover/cover_opt.png", help="Path to cover image (optional)")
    parser.add_argument("--cover-fit", choices=["contain", "cover"], default="contain", help="Cover image fit mode (default: contain)")
    parser.add_argument("--fonts", default="assets/fonts", help="Path to fonts directory (auto-discovers system Vazirmatn if omitted)")
    parser.add_argument("--page-size", default="a4", help="Trim size preset (a4, b5, letter, vaziri, raqei, roghi, 6x9) or custom CSS size")
    parser.add_argument("--margins", default=None, help="Custom CSS page margins e.g. '22mm 20mm 22mm 20mm'")
    parser.add_argument("--toc-depth", type=int, default=3, help="Maximum heading depth in TOC & PDF bookmarks (default: 3)")
    parser.add_argument("--no-toc", action="store_true", help="Omit printed Table of Contents (bookmarks are still embedded)")
    parser.add_argument("--no-title-page", action="store_true", help="Omit generated Persian title/colophon page")
    parser.add_argument("--no-running-header", action="store_true", help="Suppress running book/chapter headers")
    parser.add_argument("--no-page-numbers", action="store_true", help="Suppress bottom Persian page numbers")
    parser.add_argument("--keep-html", default=None, help="Optional path to save intermediate HTML for inspection")
    parser.add_argument("--chrome", default=None, help="Explicit path to google-chrome/chromium binary")
    args = parser.parse_args()

    ok = build_pdf(
        input_dir=args.input,
        output_pdf=args.output,
        metadata_file=args.metadata,
        css_file=args.css,
        print_css_file=args.print_css,
        cover_image=args.cover,
        fonts_dir=args.fonts,
        page_size=args.page_size,
        margins=args.margins,
        cover_fit=args.cover_fit,
        include_toc=not args.no_toc,
        toc_depth=args.toc_depth,
        include_title_page=not args.no_title_page,
        running_header=not args.no_running_header,
        page_numbers=not args.no_page_numbers,
        keep_html=args.keep_html,
        chrome_path=args.chrome,
        engine=args.engine,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
