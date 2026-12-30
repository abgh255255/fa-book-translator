#!/usr/bin/env python3
"""
generate_tts_edition.py
Smart mechanical pre-processor that prepares Reading/Textbook Persian markdown chapters
for Audiobook/TTS rewriting (e.g., ElevenLabs Reader):

What it cleans automatically (Python stdlib only):
- Removes markdown images, footnote markers/definitions, HTML comments, and safe HTML tags
- Converts markdown links [text](url) -> text and strips bare URLs
- Removes parenthetical Latin glosses/names after Persian text (e.g., 'نام (Name)' -> 'نام')
- Strips trailing colons/periods from headings for clean TTS chapter navigation

What it marks for semantic human/LLM rewriting (never mangles silently):
- Fenced code blocks -> annotated with [[TODO:TTS ...]]
- Display math blocks ($$...$$) -> annotated with [[TODO:TTS ...]]
- Markdown pipe tables -> annotated with [[TODO:TTS ...]]
- Lines containing inline LaTeX math ($...$) -> annotated with [[TODO:TTS ...]]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SAFE_HTML_TAG_RE = re.compile(
    r"</?(?:div|span|p|br|img|figure|figcaption|sup|sub|bdi|a|table|thead|tbody|tr|td|th|hr|small|center|em|strong)\b[^>]*>",
    re.IGNORECASE,
)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
BARE_URL_RE = re.compile(r"https?://\S+")
FOOTNOTE_DEF_RE = re.compile(r"^\[\^\w+\]:.*$")
FOOTNOTE_REF_RE = re.compile(r"\[\^\w+\]")
PERSIAN_LATIN_PAREN_RE = re.compile(r"([آ-ی])\s*\([A-Za-z][^()\nآ-ی]*\)")
INLINE_MATH_RE = re.compile(r"(?<!\\)\$[^$\n]+(?<!\\)\$")
PIPE_TABLE_RE = re.compile(r"^\s*\|.*\|\s*$")


def clean_prose_line(line: str, rstrip: bool = True) -> str:
    if FOOTNOTE_DEF_RE.match(line.strip()):
        return ""

    if line.startswith("#"):
        cleaned = MD_LINK_RE.sub(r"\1", line)
        cleaned = SAFE_HTML_TAG_RE.sub("", cleaned)
        cleaned = PERSIAN_LATIN_PAREN_RE.sub(r"\1", cleaned)
        cleaned = re.sub(r"[:.؟!؛\s]+$", "", cleaned)
        return cleaned

    cleaned = MD_IMAGE_RE.sub("", line)
    cleaned = HTML_COMMENT_RE.sub("", cleaned)
    cleaned = SAFE_HTML_TAG_RE.sub("", cleaned)
    cleaned = MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = BARE_URL_RE.sub("", cleaned)
    cleaned = FOOTNOTE_REF_RE.sub("", cleaned)
    cleaned = PERSIAN_LATIN_PAREN_RE.sub(r"\1", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\[\s*\]", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([،.؛:!؟])", r"\1", cleaned)
    return cleaned.rstrip() if rstrip else cleaned


def convert_textbook_to_tts(input_path: Path, output_path: Path) -> dict[str, int]:
    raw = input_path.read_text(encoding="utf-8-sig")
    raw = HTML_COMMENT_RE.sub("", raw)
    lines = raw.splitlines()

    out: list[str] = []
    counts = {"code": 0, "display_math": 0, "inline_math": 0, "tables": 0}
    in_code = False
    in_math = False
    in_table = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                counts["code"] += 1
                out.append("[[TODO:TTS - بلوک کد زیر را به روایت فارسی روان بازنویسی کرده و خود کد را حذف کنید]]")
            else:
                in_code = False
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue

        if stripped.startswith("$$"):
            if not in_math:
                counts["display_math"] += 1
                out.append("[[TODO:TTS - فرمول زیر را به روایت فارسی شهودی بازنویسی کرده و لاتک را حذف کنید]]")
                if stripped == "$$" or not stripped.endswith("$$") or len(stripped) == 2:
                    in_math = True
            else:
                in_math = False
            out.append(line)
            continue
        if in_math:
            out.append(line)
            continue

        if PIPE_TABLE_RE.match(line):
            if not in_table:
                in_table = True
                counts["tables"] += 1
                out.append("[[TODO:TTS - نکات کلیدی جدول زیر را در ۱ تا ۲ جمله فارسی بیان کرده و جدول را حذف کنید]]")
            out.append(line)
            continue
        in_table = False

        if INLINE_MATH_RE.search(line):
            counts["inline_math"] += 1
            out.append("[[TODO:TTS - فرمول درون‌خطی خط زیر را به فارسی گفتاری بازنویسی کنید]]")
            parts = INLINE_MATH_RE.split(line)
            maths = INLINE_MATH_RE.findall(line)
            rebuilt = []
            for i, part in enumerate(parts):
                rebuilt.append(clean_prose_line(part, rstrip=False))
                if i < len(maths):
                    rebuilt.append(maths[i])
            out.append("".join(rebuilt).rstrip())
        else:
            out.append(clean_prose_line(line))

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")

    todos = sum(counts.values())
    print(
        f"  Prepared: {input_path} -> {output_path} "
        f"(TODOs: {todos} | code={counts['code']}, display_math={counts['display_math']}, "
        f"inline_math={counts['inline_math']}, tables={counts['tables']})"
    )
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-process Persian textbook markdown for TTS/Audiobook editing.")
    parser.add_argument("--input", default="translated", help="Input markdown file or directory")
    parser.add_argument("--output", default="translated_tts", help="Output TTS markdown file or directory")
    args = parser.parse_args()

    in_path = Path(args.input)
    out_path = Path(args.output)

    if not in_path.exists():
        print(f"Error: Input path not found: {in_path}", file=sys.stderr)
        return 1

    if in_path.is_file():
        target_file = (
            out_path / (in_path.name.replace(".fa.md", ".tts.md") if in_path.name.endswith(".fa.md") else in_path.stem + ".tts.md")
            if out_path.is_dir()
            else out_path
        )
        convert_textbook_to_tts(in_path, target_file)
        return 0

    files = sorted(p for p in in_path.iterdir() if p.is_file() and p.suffix == ".md" and not p.name.endswith(".tts.md"))
    if not files:
        print(f"Error: No source markdown files found in {in_path}", file=sys.stderr)
        return 1

    print(f"Preparing {len(files)} file(s) for TTS edition...")
    totals = {"code": 0, "display_math": 0, "inline_math": 0, "tables": 0}
    for f in files:
        base = f.name[:-6] if f.name.endswith(".fa.md") else f.stem
        c = convert_textbook_to_tts(f, out_path / f"{base}.tts.md")
        for k in totals:
            totals[k] += c[k]

    total_todos = sum(totals.values())
    if total_todos > 0:
        print(f"\nNext step: Rewrite {total_todos} [[TODO:TTS ...]] block(s) into smooth spoken Persian, then run validate_translation.py --tts.")
    else:
        print("\nDone: No TODO blocks remaining; run validate_translation.py --tts to verify.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
