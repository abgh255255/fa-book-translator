#!/usr/bin/env python3
"""Bridge script: convert book-input.json (Word pipeline) into Markdown chapters + metadata.yaml
so a single translated project can publish to DOCX, EPUB3, RTL PDF, and Audiobook/TTS EPUB3.

Usage:
  python book_json_to_md.py book-input.json --out-dir translated --meta-out epub_config/metadata.yaml
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def _yaml_quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip()
    return f'"{escaped}"'


def _slugify(idx: int, title: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", title, flags=re.UNICODE).strip()
    clean = re.sub(r"[-\s]+", "_", clean)[:40] or f"chapter_{idx:02d}"
    return f"{idx:02d}_{clean}.fa.md"


def _escape_md_cell(val: str) -> str:
    return str(val).replace("|", "\\|").replace("\n", "<br/>").strip()


def convert(input_json: Path, out_dir: Path, meta_out: Path | None = None) -> list[Path]:
    data = json.loads(input_json.read_text(encoding="utf-8-sig"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # Prepare whole-book first-occurrence footnotes map
    footnotes = data.get("footnotes", [])
    pending_notes = [(i + 1, fn["anchor"], fn["note"]) for i, fn in enumerate(footnotes) if fn.get("anchor")]
    placed_ids: set[int] = set()

    def inject_footnotes(text: str, chapter_defs: list[tuple[int, str]]) -> str:
        for fid, anchor, note in pending_notes:
            if fid in placed_ids:
                continue
            if anchor in text:
                text = text.replace(anchor, f"{anchor}[^{fid}]", 1)
                placed_ids.add(fid)
                chapter_defs.append((fid, note))
        return text

    written: list[Path] = []
    for ci, chapter in enumerate(data.get("chapters", []), 1):
        lines: list[str] = [f"# {chapter['title']}", ""]
        chapter_defs: list[tuple[int, str]] = []
        num_counter = 0

        for block in chapter.get("blocks", []):
            typ = block.get("type", "paragraph")
            txt = block.get("text", "")

            if typ != "number":
                num_counter = 0

            if typ == "page_break":
                lines.extend(["---", ""])
                continue

            if typ == "heading2":
                lines.extend([f"## {inject_footnotes(txt, chapter_defs)}", ""])
            elif typ == "heading3":
                lines.extend([f"### {inject_footnotes(txt, chapter_defs)}", ""])
            elif typ == "quote":
                q = inject_footnotes(txt, chapter_defs)
                for qline in q.splitlines():
                    lines.append(f"> {qline}")
                lines.append("")
            elif typ == "bullet":
                lines.append(f"- {inject_footnotes(txt, chapter_defs)}")
            elif typ == "number":
                num_counter += 1
                lines.append(f"{num_counter}. {inject_footnotes(txt, chapter_defs)}")
            elif typ == "box_lead":
                lines.extend([f"> **{inject_footnotes(txt, chapter_defs)}**", ">"])
            elif typ == "box_text":
                lines.extend([f"> {inject_footnotes(txt, chapter_defs)}", ""])
            elif typ == "caption":
                lines.extend([f"*{inject_footnotes(txt, chapter_defs)}*", ""])
            elif typ == "table_note":
                lines.extend([f"*{inject_footnotes(txt, chapter_defs)}*", ""])
            elif typ == "code":
                lang = block.get("language", "")
                lines.extend([f"```{lang}", txt, "```", ""])
            elif typ == "math":
                lines.extend(["$$", txt, "$$", ""])
            elif typ == "table":
                rows = block.get("rows", [])
                if not rows:
                    continue
                cols = max(len(r) for r in rows)
                padded = [list(r) + [""] * (cols - len(r)) for r in rows]
                hdr = " | ".join(_escape_md_cell(c) for c in padded[0])
                sep = " | ".join("---" for _ in range(cols))
                lines.append(f"| {hdr} |")
                lines.append(f"| {sep} |")
                for row in padded[1:]:
                    lines.append("| " + " | ".join(_escape_md_cell(c) for c in row) + " |")
                lines.append("")
            elif typ in ("image", "figure"):
                img_path = block.get("path", "")
                cap = block.get("caption") or block.get("alt_text") or txt or ""
                lines.extend([f"![{cap}]({img_path})", ""])
                if cap:
                    lines.extend([f"*{cap}*", ""])
            else:
                if lines and lines[-1].startswith(("- ", "1.", "2.", "3.")):
                    lines.append("")
                lines.extend([inject_footnotes(txt, chapter_defs), ""])

        if chapter_defs:
            lines.append("")
            for fid, note in chapter_defs:
                lines.append(f"[^{fid}]: {note}")
            lines.append("")

        out_path = out_dir / _slugify(ci, chapter["title"])
        out_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        written.append(out_path)
        print(f"  Exported: {out_path}")

    if meta_out:
        meta_out.parent.mkdir(parents=True, exist_ok=True)
        meta_lines = [
            "---",
            f"title: {_yaml_quote(data.get('book_title', 'عنوان کتاب'))}",
        ]
        if data.get("book_subtitle"):
            meta_lines.append(f"subtitle: {_yaml_quote(data['book_subtitle'])}")
        if data.get("author_line"):
            meta_lines.extend(["creator:", "  - role: author", f"    text: {_yaml_quote(data['author_line'])}"])
        if data.get("translator_line"):
            meta_lines.extend(["contributor:", "  - role: translator", f"    text: {_yaml_quote(data['translator_line'])}"])
        meta_lines.extend([
            'language: "fa"',
            'direction: "rtl"',
        ])
        if data.get("publisher_line"):
            meta_lines.append(f"publisher: {_yaml_quote(data['publisher_line'])}")
        meta_lines.append("...")
        meta_out.write_text("\n".join(meta_lines) + "\n", encoding="utf-8")
        print(f"  Exported metadata: {meta_out}")

    unplaced = [anchor for fid, anchor, _ in pending_notes if fid not in placed_ids]
    if unplaced:
        print(f"WARNING: {len(unplaced)} footnote anchor(s) were not matched during Markdown export: {unplaced[:5]}")

    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input_json", help="Path to book-input.json")
    ap.add_argument("--out-dir", default="translated", help="Output directory for *.fa.md chapter files")
    ap.add_argument("--meta-out", default=None, help="Optional path to write metadata.yaml for EPUB/PDF builders")
    args = ap.parse_args()
    convert(Path(args.input_json), Path(args.out_dir), Path(args.meta_out) if args.meta_out else None)


if __name__ == "__main__":
    main()
