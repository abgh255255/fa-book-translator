#!/usr/bin/env python3
"""
persian_fallback.py
Zero-dependency (Python stdlib only) fallback engines for Gemini Web & offline sandboxes:
  1. markdown_to_html(): Semantic Markdown -> valid XHTML5 converter (RTL, tables, code, math, images, footnotes, TOC)
  2. build_pure_python_epub(): Spec-compliant RTL EPUB3 (+ NCX) packager without Pandoc
  3. shape_persian_text() / bidi_visual_line(): Pure-Python Persian contextual shaper (with ZWNJ
     and Lam-Alef ligatures) + BiDi visual line reorderer for ReportLab without arabic_reshaper/python-bidi
"""

from __future__ import annotations

import datetime
import html
import mimetypes
import os
import re
import uuid
import zipfile
from pathlib import Path
from urllib.parse import unquote


PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
LATIN_PAREN_RE = re.compile(r"\([A-Za-z][A-Za-z0-9\s,\.\-–—/+'&:_]*\)")


def to_persian_digits(val) -> str:
    return str(val).translate(PERSIAN_DIGITS)


# ==============================================================================
# 1. Pure-Python Persian Contextual Shaper & BiDi Reorderer (for ReportLab)
# ==============================================================================

# Map: char -> (isolated, final, initial, medial) — None means does not connect to next char
_FORMS: dict[str, tuple[str, str, str | None, str | None]] = {
    "\u0621": ("\uFE80", "\uFE80", None, None),          # ء
    "\u0622": ("\uFE81", "\uFE82", None, None),          # آ
    "\u0623": ("\uFE83", "\uFE84", None, None),          # أ
    "\u0624": ("\uFE85", "\uFE86", None, None),          # ؤ
    "\u0625": ("\uFE87", "\uFE88", None, None),          # إ
    "\u0626": ("\uFE89", "\uFE8A", "\uFE8B", "\uFE8C"),  # ئ
    "\u0627": ("\uFE8D", "\uFE8E", None, None),          # ا
    "\u0628": ("\uFE8F", "\uFE90", "\uFE91", "\uFE92"),  # ب
    "\u0629": ("\uFE93", "\uFE94", None, None),          # ة
    "\u062A": ("\uFE95", "\uFE96", "\uFE97", "\uFE98"),  # ت
    "\u062B": ("\uFE99", "\uFE9A", "\uFE9B", "\uFE9C"),  # ث
    "\u062C": ("\uFE9D", "\uFE9E", "\uFE9F", "\uFEA0"),  # ج
    "\u062D": ("\uFEA1", "\uFEA2", "\uFEA3", "\uFEA4"),  # ح
    "\u062E": ("\uFEA5", "\uFEA6", "\uFEA7", "\uFEA8"),  # خ
    "\u062F": ("\uFEA9", "\uFEAA", None, None),          # د
    "\u0630": ("\uFEAB", "\uFEAC", None, None),          # ذ
    "\u0631": ("\uFEAD", "\uFEAE", None, None),          # ر
    "\u0632": ("\uFEAF", "\uFEB0", None, None),          # ز
    "\u0633": ("\uFEB1", "\uFEB2", "\uFEB3", "\uFEB4"),  # س
    "\u0634": ("\uFEB5", "\uFEB6", "\uFEB7", "\uFEB8"),  # ش
    "\u0635": ("\uFEB9", "\uFEBA", "\uFEBB", "\uFEBC"),  # ص
    "\u0636": ("\uFEBD", "\uFEBE", "\uFEBF", "\uFEC0"),  # ض
    "\u0637": ("\uFEC1", "\uFEC2", "\uFEC3", "\uFEC4"),  # ط
    "\u0638": ("\uFEC5", "\uFEC6", "\uFEC7", "\uFEC8"),  # ظ
    "\u0639": ("\uFEC9", "\uFECA", "\uFECB", "\uFECC"),  # ع
    "\u063A": ("\uFECD", "\uFECE", "\uFECF", "\uFED0"),  # غ
    "\u0640": ("\u0640", "\u0640", "\u0640", "\u0640"),  # ـ tatweel
    "\u0641": ("\uFED1", "\uFED2", "\uFED3", "\uFED4"),  # ف
    "\u0642": ("\uFED5", "\uFED6", "\uFED7", "\uFED8"),  # ق
    "\u0643": ("\uFED9", "\uFEDA", "\uFEDB", "\uFEDC"),  # ك (Arabic Kaf)
    "\u0644": ("\uFEDD", "\uFEDE", "\uFEDF", "\uFEE0"),  # ل
    "\u0645": ("\uFEE1", "\uFEE2", "\uFEE3", "\uFEE4"),  # م
    "\u0646": ("\uFEE5", "\uFEE6", "\uFEE7", "\uFEE8"),  # ن
    "\u0647": ("\uFEE9", "\uFEEA", "\uFEEB", "\uFEEC"),  # ه
    "\u0648": ("\uFEED", "\uFEEE", None, None),          # و
    "\u0649": ("\uFEEF", "\uFEF0", None, None),          # ى
    "\u064A": ("\uFEF1", "\uFEF2", "\uFEF3", "\uFEF4"),  # ي (Arabic Yeh)
    # Persian letters
    "\u067E": ("\uFB56", "\uFB57", "\uFB58", "\uFB59"),  # پ
    "\u0686": ("\uFB7A", "\uFB7B", "\uFB7C", "\uFB7D"),  # چ
    "\u0698": ("\uFB8A", "\uFB8B", None, None),          # ژ
    "\u06A9": ("\uFB8E", "\uFB8F", "\uFB90", "\uFB91"),  # ک (Persian Kaf)
    "\u06AF": ("\uFB92", "\uFB93", "\uFB94", "\uFB95"),  # گ
    "\u06C0": ("\uFBA4", "\uFBA5", None, None),          # ۀ (Heh with Yeh above)
    "\u06CC": ("\uFBFC", "\uFBFD", "\uFBFE", "\uFBFF"),  # ی (Persian Yeh)
}

_LAM_ALEF: dict[str, tuple[str, str]] = {
    "\u0622": ("\uFEF5", "\uFEF6"),  # لآ
    "\u0623": ("\uFEF7", "\uFEF8"),  # لأ
    "\u0625": ("\uFEF9", "\uFEFA"),  # لإ
    "\u0627": ("\uFEFB", "\uFEFC"),  # لا
}

# Transparent combining marks (tashkeel / Persian diacritics like fatHa, kasra, damma, shadda, sukun)
def _is_diacritic(ch: str) -> bool:
    cp = ord(ch)
    return (0x064B <= cp <= 0x065F) or cp == 0x0670 or (0x06D6 <= cp <= 0x06ED)


def _is_rtl_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x0600 <= cp <= 0x06FF and not (0x06F0 <= cp <= 0x06F9) and not (0x0660 <= cp <= 0x0669))
        or (0x0750 <= cp <= 0x077F)
        or (0x08A0 <= cp <= 0x08FF)
        or (0xFB50 <= cp <= 0xFDFF)
        or (0xFE70 <= cp <= 0xFEFF)
    )


def _is_persian_or_arabic_digit(ch: str) -> bool:
    cp = ord(ch)
    return (0x06F0 <= cp <= 0x06F9) or (0x0660 <= cp <= 0x0669)


def _connects_after(ch: str) -> bool:
    spec = _FORMS.get(ch)
    return spec is not None and spec[2] is not None


def _connects_before(ch: str) -> bool:
    return ch in _FORMS and ch != "\u0621"


def shape_persian_text(text: str, strip_zwnj: bool = True) -> str:
    """Apply contextual Persian/Arabic cursive shaping (with ZWNJ and Lam-Alef ligatures)."""
    # Normalize Persian/Arabic presentation cleanly without touching LTR characters
    chars = list(text)
    n = len(chars)
    out: list[str] = []

    def prev_base_char(idx: int) -> str | None:
        j = idx - 1
        while j >= 0:
            c = chars[j]
            if _is_diacritic(c):
                j -= 1
                continue
            return c
        return None

    def next_base_char(idx: int) -> str | None:
        j = idx + 1
        while j < n:
            c = chars[j]
            if _is_diacritic(c):
                j += 1
                continue
            return c
        return None

    i = 0
    while i < n:
        ch = chars[i]
        if ch == "\u200c":  # ZWNJ breaks cursive joining
            if not strip_zwnj:
                out.append(ch)
            i += 1
            continue

        if ch not in _FORMS:
            out.append(ch)
            i += 1
            continue

        prev_c = prev_base_char(i)
        conn_prev = prev_c is not None and _connects_after(prev_c)

        # Check Lam-Alef ligature (skipping optional diacritics between Lam and Alef)
        if ch == "\u0644":
            j = i + 1
            diacs: list[str] = []
            while j < n and _is_diacritic(chars[j]):
                diacs.append(chars[j])
                j += 1
            if j < n and chars[j] in _LAM_ALEF:
                iso_la, fin_la = _LAM_ALEF[chars[j]]
                out.append(fin_la if conn_prev else iso_la)
                out.extend(diacs)
                i = j + 1
                continue

        next_c = next_base_char(i)
        conn_next = (
            _connects_after(ch)
            and next_c is not None
            and next_c != "\u200c"
            and _connects_before(next_c)
        )

        iso, fin, ini, med = _FORMS[ch]
        if conn_prev and conn_next and med is not None:
            out.append(med)
        elif conn_prev:
            out.append(fin)
        elif conn_next and ini is not None:
            out.append(ini)
        else:
            out.append(iso)
        i += 1

    return "".join(out)


_MIRROR_MAP = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def bidi_visual_line(logical_line: str) -> str:
    """
    Convert one already-wrapped logical Persian+English line into visual left-to-right display order
    suitable for ReportLab drawing (pure Python, zero external dependencies).
    """
    if not logical_line:
        return ""

    shaped = shape_persian_text(logical_line, strip_zwnj=True)

    # Check if line has any RTL character; pure LTR lines (e.g. code/English) pass through untouched
    if not any(_is_rtl_char(c) for c in shaped):
        return shaped

    # Tokenize into LTR runs (ASCII letters/digits/code, or Persian/Arabic digit runs) vs RTL/neutral runs
    # Keep ASCII parenthetical phrases like "(Gradient Descent)" or "Real-time PCR" or "clip_grad_norm_" intact as LTR
    ltr_token_re = re.compile(
        r"(?:\([A-Za-z0-9][A-Za-z0-9\s,\.\-–—/+'&:_]*\))"
        r"|(?:[A-Za-z][A-Za-z0-9_\.\-/+:#']*(?:\s+[A-Za-z][A-Za-z0-9_\.\-/+:#']*)*)"
        r"|(?:[\u06F0-\u06F9\u0660-\u06690-9]+(?:[\.\-/،:][\u06F0-\u06F9\u0660-\u06690-9]+)*)"
    )

    segments: list[tuple[str, str]] = []  # ("ltr"|"rtl", text)
    pos = 0
    for m in ltr_token_re.finditer(shaped):
        if m.start() > pos:
            segments.append(("rtl", shaped[pos : m.start()]))
        segments.append(("ltr", m.group(0)))
        pos = m.end()
    if pos < len(shaped):
        segments.append(("rtl", shaped[pos:]))

    # Reverse segment order for RTL base direction; inside RTL segments reverse glyph order (preserving combining marks)
    visual_parts: list[str] = []
    for kind, seg in reversed(segments):
        if kind == "ltr":
            visual_parts.append(seg)
        else:
            # Group base char + following diacritics so diacritics stay attached to their base letter
            clusters: list[str] = []
            for ch in seg:
                if _is_diacritic(ch) and clusters:
                    clusters[-1] += ch
                else:
                    clusters.append(ch.translate(_MIRROR_MAP))
            visual_parts.append("".join(reversed(clusters)))

    return "".join(visual_parts)


def shape_for_reportlab(logical_line: str) -> str:
    """Best-effort Persian shaping + BiDi for a single wrapped line in ReportLab."""
    # Always use our deterministic pure-Python shaper (handles Persian ی/ک, ZWNJ, Lam-Alef, mixed English)
    return bidi_visual_line(logical_line)


# ==============================================================================
# 2. Pure-Python Markdown -> Valid XHTML5 Converter
# ==============================================================================

def _slugify(text: str, used: set[str]) -> str:
    clean = re.sub(r"<[^>]+>", "", text)
    clean = re.sub(r"[^\w\u0600-\u06FF\s-]", "", clean).strip().lower()
    slug = re.sub(r"[\s_]+", "-", clean) or "section"
    base = slug
    idx = 1
    while slug in used:
        idx += 1
        slug = f"{base}-{idx}"
    used.add(slug)
    return slug


def _isolate_latin_parens_html(text: str) -> str:
    """Wrap Persian-preceded pure-ASCII Latin parentheticals in <bdi dir='ltr'>."""
    if "(" not in text:
        return text

    def _repl(m: re.Match) -> str:
        prefix = text[: m.start()]
        if re.search(r"[A-Za-z0-9]\s*$", prefix):
            return m.group(0)
        cls = "ltr-inline"
        if len(m.group(0)) <= 28:
            cls += " nowrap"
        if len(m.group(0)) <= 16:
            cls += " nowrap-short"
        return f'<bdi dir="ltr" class="{cls}">{m.group(0)}</bdi>'

    return LATIN_PAREN_RE.sub(_repl, text)


def _format_inline(text: str, footnote_refs: dict[str, int]) -> str:
    """Convert inline Markdown (code, math, images, links, bold/italic, footnotes) to valid XHTML."""
    placeholders: dict[str, str] = {}

    def stash(html_snippet: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders[key] = html_snippet
        return key

    # 1. Inline code: `...`
    def _code_repl(m: re.Match) -> str:
        return stash(f"<code>{html.escape(m.group(1))}</code>")

    text = re.sub(r"`([^`]+)`", _code_repl, text)

    # 2. Inline math: $...$ (not $$)
    def _math_repl(m: re.Match) -> str:
        expr = html.escape(m.group(1).strip())
        return stash(f'<span class="math inline" dir="ltr">{expr}</span>')

    text = re.sub(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)", _math_repl, text)

    # 3. Inline images: ![alt](src)
    def _img_repl(m: re.Match) -> str:
        alt = html.escape(m.group(1), quote=True)
        src = html.escape(m.group(2).strip(), quote=True)
        return stash(f'<img src="{src}" alt="{alt}"/>')

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _img_repl, text)

    # 4. Links: [label](url)
    def _link_repl(m: re.Match) -> str:
        label = html.escape(m.group(1))
        href = html.escape(m.group(2).strip(), quote=True)
        return stash(f'<a href="{href}">{label}</a>')

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, text)

    # 5. Footnote references: [^id]
    def _fn_repl(m: re.Match) -> str:
        fn_id = m.group(1)
        if fn_id not in footnote_refs:
            footnote_refs[fn_id] = len(footnote_refs) + 1
        num = footnote_refs[fn_id]
        return stash(
            f'<a href="#fn-{html.escape(fn_id, quote=True)}" class="footnote-ref" id="fnref-{html.escape(fn_id, quote=True)}">'
            f"<sup>{to_persian_digits(num)}</sup></a>"
        )

    text = re.sub(r"\[\^([^\]]+)\]", _fn_repl, text)

    # Escape remaining HTML entities safely
    text = html.escape(text)

    # Bold+Italic, Bold, Italic
    text = re.sub(r"\*\*\*([^\*]+)\*\*\*", r"<strong><em>\1</em></strong>", text)
    text = re.sub(r"\*\*([^\*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"<em>\1</em>", text)

    # BiDi isolate pure-ASCII Latin parentheticals
    text = _isolate_latin_parens_html(text)

    # Restore stashed snippets
    for key, val in placeholders.items():
        text = text.replace(key, val)
    return text


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def markdown_to_xhtml(
    md_text: str,
    used_slugs: set[str] | None = None,
) -> tuple[str, list[tuple[int, str, str]]]:
    """
    Convert Persian technical Markdown to clean, valid XHTML5 body markup.
    Returns (xhtml_body, headings_list) where headings_list has (level, plain_title, slug_id).
    """
    if used_slugs is None:
        used_slugs = set()

    # Extract footnote definitions [^id]: text
    footnote_defs: dict[str, str] = {}
    cleaned_lines: list[str] = []
    for line in md_text.splitlines():
        m_fn = re.match(r"^\[\^([^\]]+)\]:\s*(.+)$", line)
        if m_fn:
            footnote_defs[m_fn.group(1)] = m_fn.group(2).strip()
        else:
            cleaned_lines.append(line)

    lines = cleaned_lines
    n = len(lines)
    i = 0
    out: list[str] = []
    headings: list[tuple[int, str, str]] = []
    footnote_refs: dict[str, int] = {}

    def flush_paragraph(buf: list[str]) -> None:
        if not buf:
            return
        joined = " ".join(s.strip() for s in buf).strip()
        if not joined:
            return
        # Standalone image -> <figure>
        m_fig = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", joined)
        if m_fig:
            alt = html.escape(m_fig.group(1), quote=True)
            src = html.escape(m_fig.group(2).strip(), quote=True)
            cap = f"<figcaption>{html.escape(m_fig.group(1))}</figcaption>" if m_fig.group(1).strip() else ""
            out.append(f'<figure><img src="{src}" alt="{alt}"/>{cap}</figure>')
        else:
            out.append(f"<p>{_format_inline(joined, footnote_refs)}</p>")
        buf.clear()

    para_buf: list[str] = []

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            flush_paragraph(para_buf)
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            flush_paragraph(para_buf)
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing ```
            cls_attr = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
            code_escaped = html.escape("\n".join(code_lines))
            keep_cls = " keep-together" if len(code_lines) <= 24 else ""
            out.append(f'<pre dir="ltr" class="{keep_cls.strip()}"><code{cls_attr}>{code_escaped}</code></pre>')
            continue

        # Display math block $$...$$
        if stripped.startswith("$$"):
            flush_paragraph(para_buf)
            if stripped.endswith("$$") and len(stripped) > 4:
                expr = html.escape(stripped[2:-2].strip())
                out.append(f'<div class="math display" dir="ltr">{expr}</div>')
                i += 1
            else:
                math_lines = [stripped[2:]]
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    math_lines.append(lines[i])
                    i += 1
                if i < n:
                    math_lines.append(lines[i].strip()[:-2])
                    i += 1
                expr = html.escape("\n".join(math_lines).strip())
                out.append(f'<div class="math display" dir="ltr">{expr}</div>')
            continue

        # Heading # .. ######
        m_head = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if m_head:
            flush_paragraph(para_buf)
            lvl = len(m_head.group(1))
            raw_title = m_head.group(2).strip()
            slug = _slugify(raw_title, used_slugs)
            plain_title = re.sub(r"[`*_]", "", raw_title).strip()
            headings.append((lvl, plain_title, slug))
            out.append(f'<h{lvl} id="{slug}">{_format_inline(raw_title, footnote_refs)}</h{lvl}>')
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^(\-{3,}|\*{3,}|_{3,})$", stripped):
            flush_paragraph(para_buf)
            out.append("<hr/>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            flush_paragraph(para_buf)
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            bq_html = _format_inline(" ".join(bq_lines), footnote_refs)
            out.append(f"<blockquote><p>{bq_html}</p></blockquote>")
            continue

        # Pipe Table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:\-\|]+\|?$", lines[i + 1].strip()) and "-" in lines[i + 1]:
            flush_paragraph(para_buf)
            headers = _split_table_row(line)
            i += 2  # skip header + separator
            body_rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                body_rows.append(_split_table_row(lines[i]))
                i += 1
            th_html = "".join(f"<th>{_format_inline(h, footnote_refs)}</th>" for h in headers)
            tr_htmls = []
            for row in body_rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                tds = "".join(f"<td>{_format_inline(c, footnote_refs)}</td>" for c in padded[: len(headers)])
                tr_htmls.append(f"<tr>{tds}</tr>")
            out.append(f"<table><thead><tr>{th_html}</tr></thead><tbody>{''.join(tr_htmls)}</tbody></table>")
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            flush_paragraph(para_buf)
            items: list[str] = []
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*+]\s+", "", lines[i].strip())
                items.append(f"<li>{_format_inline(item_txt, footnote_refs)}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+[\.\)]\s+", stripped):
            flush_paragraph(para_buf)
            items = []
            while i < n and re.match(r"^\d+[\.\)]\s+", lines[i].strip()):
                item_txt = re.sub(r"^\d+[\.\)]\s+", "", lines[i].strip())
                items.append(f"<li>{_format_inline(item_txt, footnote_refs)}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Regular paragraph line
        para_buf.append(line)
        i += 1

    flush_paragraph(para_buf)

    # Append chapter/document footnotes if any referenced or defined
    ordered_fns = list(footnote_refs.keys())
    for k in footnote_defs:
        if k not in ordered_fns:
            ordered_fns.append(k)
    if ordered_fns and any(k in footnote_defs for k in ordered_fns):
        fn_items = []
        for k in ordered_fns:
            if k in footnote_defs:
                fn_items.append(
                    f'<li id="fn-{html.escape(k, quote=True)}"><p>{_format_inline(footnote_defs[k], footnote_refs)}</p></li>'
                )
        out.append(
            '<section id="footnotes" class="footnotes">'
            '<h2 class="footnotes-title">پانویس‌ها</h2>'
            f"<ol>{''.join(fn_items)}</ol>"
            "</section>"
        )

    return "\n".join(out), headings


# ==============================================================================
# 3. Pure-Python Spec-Compliant RTL EPUB3 Packager (Zero External Binaries)
# ==============================================================================

_MINIMAL_RTL_CSS = """
html { direction: rtl; text-align: justify; font-family: 'Vazirmatn', Tahoma, sans-serif; line-height: 1.85; }
body { margin: 1.2em 1.5em; color: #1f2937; background: #ffffff; }
h1, h2, h3 { text-align: right; color: #0f172a; }
pre { direction: ltr; text-align: left; font-family: monospace; background: #f8fafc; padding: 0.9em; border: 1px solid #e2e8f0; border-radius: 6px; white-space: pre-wrap; }
code { direction: ltr; unicode-bidi: isolate; font-family: monospace; }
blockquote { border-right: 4px solid #3b82f6; background: #f0f7ff; padding: 0.8em 1.2em; margin: 1.2em 0; }
table { width: 100%; border-collapse: collapse; margin: 1.2em 0; }
th, td { border: 1px solid #cbd5e1; padding: 0.5em 0.8em; text-align: right; }
th { background: #f1f5f9; }
figure { text-align: center; margin: 1.4em 0; }
figure img { max-width: 98%; height: auto; }
bdi { unicode-bidi: isolate; }
"""


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    explicit = {
        ".ttf": "font/ttf",
        ".otf": "font/otf",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    if ext in explicit:
        return explicit[ext]
    mt, _ = mimetypes.guess_type(str(path))
    return mt or "application/octet-stream"


def build_pure_python_epub(
    chapter_paths: list[Path],
    output_epub: Path,
    meta: dict,
    css_path: Path | None = None,
    cover_image: Path | None = None,
    font_paths: list[Path] | None = None,
    toc_depth: int = 3,
    search_roots: list[Path] | None = None,
) -> bool:
    """
    Build a standards-compliant RTL EPUB3 (+ NCX) container using ONLY Python's standard library.
    Designed as an automatic fallback when Pandoc is unavailable (e.g., Gemini Web sandbox).
    """
    output_epub.parent.mkdir(parents=True, exist_ok=True)
    roots = search_roots or [Path.cwd()]
    css_text = css_path.read_text(encoding="utf-8") if (css_path and css_path.exists()) else _MINIMAL_RTL_CSS

    book_title = meta.get("title") or output_epub.stem
    authors = meta.get("authors") or []
    translators = meta.get("translators") or []
    language = meta.get("language") or "fa"
    publisher = meta.get("publisher") or ""
    description = meta.get("description") or ""
    rights = meta.get("rights") or ""
    book_uuid = f"urn:uuid:{uuid.uuid4()}"
    modified_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    media_map: dict[Path, str] = {}  # resolved local path -> EPUB internal path "media/img_N.ext"
    manifest_items: list[tuple[str, str, str, str]] = []  # (id, href, media_type, properties)
    spine_ids: list[str] = []
    toc_entries: list[tuple[int, str, str]] = []  # (level, title, href)
    chapter_xhtmls: list[tuple[str, str]] = []  # (filename, xhtml_content)
    used_slugs: set[str] = set()

    def register_media(src_str: str) -> str | None:
        raw = unquote(src_str.strip())
        if raw.startswith(("http://", "https://", "data:")):
            return None
        p = Path(raw)
        candidates = [p] if p.is_absolute() else [r / raw for r in roots]
        for cand in candidates:
            if cand.exists() and cand.is_file():
                resolved = cand.resolve()
                if resolved not in media_map:
                    rel_href = f"media/asset_{len(media_map) + 1}{resolved.suffix.lower()}"
                    media_map[resolved] = rel_href
                return media_map[resolved]
        return None

    # Optional cover page
    cover_href: str | None = None
    if cover_image and cover_image.exists():
        cover_resolved = cover_image.resolve()
        cover_href = f"media/cover{cover_resolved.suffix.lower()}"
        media_map[cover_resolved] = cover_href
        cover_xhtml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{html.escape(language)}" dir="rtl">\n'
            '<head><meta charset="utf-8"/><title>جلد کتاب</title>'
            '<style>html,body{margin:0;padding:0;height:100%;text-align:center;background:#fff;}'
            'img{max-width:100%;max-height:100%;object-fit:contain;}</style></head>\n'
            f'<body><div style="text-align:center;"><img src="../{cover_href}" alt="جلد کتاب"/></div></body>\n'
            '</html>\n'
        )
        chapter_xhtmls.append(("text/cover.xhtml", cover_xhtml))
        manifest_items.append(("cover-page", "text/cover.xhtml", "application/xhtml+xml", ""))
        spine_ids.append("cover-page")

    # Convert each markdown chapter into an XHTML5 file
    img_src_re = re.compile(r'<img\s+([^>]*?)src="([^"]+)"([^>]*?)/>')

    for idx, ch_path in enumerate(chapter_paths, 1):
        md_text = ch_path.read_text(encoding="utf-8")
        body_html, headings = markdown_to_xhtml(md_text, used_slugs=used_slugs)

        # Rewrite local image src paths into ../media/...
        def _rewrite_img(m: re.Match) -> str:
            mapped = register_media(m.group(2))
            new_src = f"../{mapped}" if mapped else m.group(2)
            return f'<img {m.group(1)}src="{html.escape(new_src, quote=True)}"{m.group(3)}/>'

        body_html = img_src_re.sub(_rewrite_img, body_html)

        ch_title = headings[0][1] if headings else ch_path.stem
        ch_file = f"text/ch{idx:03d}.xhtml"
        ch_id = f"ch{idx:03d}"

        for lvl, title, slug in headings:
            if lvl <= toc_depth:
                toc_entries.append((lvl, title, f"{ch_file}#{slug}"))

        xhtml_doc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{html.escape(language)}" dir="rtl">\n'
            '<head>\n'
            '  <meta charset="utf-8"/>\n'
            f'  <title>{html.escape(ch_title)}</title>\n'
            '  <link rel="stylesheet" type="text/css" href="../styles/stylesheet.css"/>\n'
            '</head>\n'
            f'<body>\n{body_html}\n</body>\n'
            '</html>\n'
        )
        chapter_xhtmls.append((ch_file, xhtml_doc))
        manifest_items.append((ch_id, ch_file, "application/xhtml+xml", ""))
        spine_ids.append(ch_id)

    # Register CSS, Media, Fonts
    manifest_items.append(("css-main", "styles/stylesheet.css", "text/css", ""))
    for m_idx, (local_p, rel_href) in enumerate(media_map.items(), 1):
        props = "cover-image" if rel_href == cover_href else ""
        manifest_items.append((f"media-{m_idx}", rel_href, _guess_mime(local_p), props))

    embedded_fonts: list[tuple[Path, str]] = []
    for f_idx, fpath in enumerate(font_paths or [], 1):
        if fpath.exists() and fpath.is_file():
            rel_font = f"fonts/{fpath.name}"
            embedded_fonts.append((fpath.resolve(), rel_font))
            manifest_items.append((f"font-{f_idx}", rel_font, _guess_mime(fpath), ""))

    # Build nav.xhtml (EPUB3 TOC)
    nav_li = "\n".join(
        f'      <li class="toc-l{lvl}"><a href="{html.escape(href, quote=True)}">{html.escape(title)}</a></li>'
        for lvl, title, href in toc_entries
    )
    nav_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'xml:lang="{html.escape(language)}" dir="rtl">\n'
        '<head><meta charset="utf-8"/><title>فهرست مطالب</title>'
        '<link rel="stylesheet" type="text/css" href="styles/stylesheet.css"/></head>\n'
        '<body>\n'
        '  <nav epub:type="toc" id="toc">\n'
        '    <h1>فهرست مطالب</h1>\n'
        f'    <ol>\n{nav_li}\n    </ol>\n'
        '  </nav>\n'
        '</body>\n'
        '</html>\n'
    )
    manifest_items.insert(0, ("nav", "nav.xhtml", "application/xhtml+xml", "nav"))

    # Build toc.ncx (legacy compatibility for ElevenLabs Reader / older Kindle / Calibre)
    ncx_points = "\n".join(
        f'    <navPoint id="np-{i}" playOrder="{i}">'
        f'<navLabel><text>{html.escape(title)}</text></navLabel>'
        f'<content src="{html.escape(href, quote=True)}"/></navPoint>'
        for i, (_lvl, title, href) in enumerate(toc_entries, 1)
    )
    toc_ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f'  <head><meta name="dtb:uid" content="{html.escape(book_uuid, quote=True)}"/></head>\n'
        f'  <docTitle><text>{html.escape(book_title)}</text></docTitle>\n'
        f'  <navMap>\n{ncx_points}\n  </navMap>\n'
        '</ncx>\n'
    )
    manifest_items.append(("ncx", "toc.ncx", "application/x-dtbncx+xml", ""))

    # Build content.opf (EPUB 3.0)
    meta_lines = [
        f'    <dc:identifier id="pub-id">{html.escape(book_uuid)}</dc:identifier>',
        f'    <dc:title>{html.escape(book_title)}</dc:title>',
        f'    <dc:language>{html.escape(language)}</dc:language>',
        f'    <meta property="dcterms:modified">{modified_iso}</meta>',
    ]
    for a in authors:
        meta_lines.append(f'    <dc:creator>{html.escape(a)}</dc:creator>')
    for t in translators:
        meta_lines.append(f'    <dc:contributor>{html.escape(t)}</dc:contributor>')
    if publisher:
        meta_lines.append(f'    <dc:publisher>{html.escape(publisher)}</dc:publisher>')
    if description:
        meta_lines.append(f'    <dc:description>{html.escape(description)}</dc:description>')
    if rights:
        meta_lines.append(f'    <dc:rights>{html.escape(rights)}</dc:rights>')

    manifest_xml = "\n".join(
        f'    <item id="{iid}" href="{href}" media-type="{mtype}"'
        + (f' properties="{props}"' if props else "")
        + "/>"
        for iid, href, mtype, props in manifest_items
    )
    spine_xml = "\n".join(f'    <itemref idref="{sid}"/>' for sid in spine_ids)

    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" dir="rtl">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        + "\n".join(meta_lines) + "\n"
        '  </metadata>\n'
        '  <manifest>\n'
        + manifest_xml + "\n"
        '  </manifest>\n'
        '  <spine toc="ncx" page-progression-direction="rtl">\n'
        + spine_xml + "\n"
        '  </spine>\n'
        '</package>\n'
    )

    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles>\n'
        '    <rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/>\n'
        '  </rootfiles>\n'
        '</container>\n'
    )

    # Write EPUB3 ZIP archive (mimetype MUST be first and stored uncompressed)
    with zipfile.ZipFile(output_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/content.opf", content_opf, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/styles/stylesheet.css", css_text, compress_type=zipfile.ZIP_DEFLATED)

        for rel_file, xhtml_doc in chapter_xhtmls:
            zf.writestr(f"EPUB/{rel_file}", xhtml_doc, compress_type=zipfile.ZIP_DEFLATED)

        for local_p, rel_href in media_map.items():
            zf.write(local_p, f"EPUB/{rel_href}", compress_type=zipfile.ZIP_DEFLATED)

        for local_p, rel_font in embedded_fonts:
            zf.write(local_p, f"EPUB/{rel_font}", compress_type=zipfile.ZIP_DEFLATED)

    return True
