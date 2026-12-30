#!/usr/bin/env python3
"""Automated technical audit for generated Persian RTL Word (.docx) files.

Checks:
  - ZIP integrity (testzip)
  - XML well-formedness across every .xml and .rels entry
  - Integer-only w:sz and w:szCs values (catches float corruption like '18.5')
  - Footnote integrity: sequential IDs 1..N, exact ref match, zero duplicates/orphans
  - Summary counts: paragraphs, Heading 1s, editable Word tables, media files, words

Usage:
  python audit_docx.py book.docx [--json]
"""
from __future__ import annotations
import argparse, json, sys, zipfile
from pathlib import Path
from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

def audit(docx_path: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    tables: list[list[int]] = []
    h1s: list[str] = []
    media: list[str] = []
    fn_ids: list[int] = []
    ref_ids: list[int] = []
    unique_notes = 0
    para_count = 0
    word_count = 0

    if not docx_path.exists():
        return {"file": str(docx_path), "ok": False, "errors": ["File does not exist"], "warnings": []}

    with zipfile.ZipFile(docx_path, "r") as z:
        zt = z.testzip()
        if zt is not None:
            errors.append(f"Corrupt ZIP entry: {zt}")
        names = z.namelist()
        media = [n for n in names if n.startswith("word/media/")]
        for n in names:
            if n.endswith(".xml") or n.endswith(".rels"):
                try:
                    etree.fromstring(z.read(n))
                except Exception as ex:
                    errors.append(f"Invalid XML in {n}: {ex}")

        doc_tree = etree.fromstring(z.read("word/document.xml"))
        for tag in ("sz", "szCs"):
            for el in doc_tree.iter(W + tag):
                v = el.get(W + "val", "")
                if not v.isdigit():
                    errors.append(f"Non-integer {tag} value: {v!r}")

        body = doc_tree.find(W + "body")
        for p in body.iter(W + "p"):
            para_count += 1
            txt = "".join(t.text or "" for t in p.iter(W + "t"))
            word_count += len(txt.split())
            ppr = p.find(W + "pPr")
            st = ppr.find(W + "pStyle") if ppr is not None else None
            if st is not None and st.get(W + "val") == "Heading1":
                h1s.append(txt.strip())

        for tbl in body.iter(W + "tbl"):
            rows = tbl.findall(W + "tr")
            cols = len(rows[0].findall(W + "tc")) if rows else 0
            tables.append([len(rows), cols])

        ref_ids = [int(r.get(W + "id")) for r in doc_tree.iter(W + "footnoteReference") if (r.get(W + "id") or "").isdigit()]
        if "word/footnotes.xml" in names:
            fn_tree = etree.fromstring(z.read("word/footnotes.xml"))
            notes = []
            for f in fn_tree:
                fid = f.get(W + "id", "")
                if fid.isdigit() and int(fid) > 0:
                    fn_ids.append(int(fid))
                    notes.append("".join(t.text or "" for t in f.iter(W + "t")).strip().lower())
            unique_notes = len(set(notes))
            if fn_ids != list(range(1, len(fn_ids) + 1)):
                warnings.append(f"Footnote IDs are not sequential 1..N (count={len(fn_ids)}).")
            if set(fn_ids) != set(ref_ids):
                orphans = sorted(set(fn_ids) - set(ref_ids))
                missing = sorted(set(ref_ids) - set(fn_ids))
                if orphans:
                    errors.append(f"Orphaned footnote(s) defined without reference: {orphans}")
                if missing:
                    errors.append(f"Missing footnote definition(s) for reference: {missing}")
            if len(ref_ids) != len(set(ref_ids)):
                errors.append("Duplicate footnoteReference IDs in document body.")
            if unique_notes < len(notes):
                warnings.append(f"Duplicate footnote text(s): {len(notes) - unique_notes}")
        elif ref_ids:
            errors.append("document.xml contains footnoteReference tags but word/footnotes.xml is missing.")

    return {
        "file": str(docx_path),
        "bytes": docx_path.stat().st_size,
        "ok": len(errors) == 0,
        "paragraphs": para_count,
        "words_approx": word_count,
        "heading1_count": len(h1s),
        "headings1": h1s,
        "tables": tables,
        "media": media,
        "footnotes_defined": len(fn_ids),
        "footnote_refs": len(ref_ids),
        "footnotes_unique": unique_notes,
        "errors": errors,
        "warnings": warnings,
    }

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("docx", help="Path to .docx file")
    ap.add_argument("--json", action="store_true", help="Output JSON report")
    args = ap.parse_args()
    res = audit(Path(args.docx))
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"AUDIT: {Path(res['file']).name} ({res.get('bytes', 0):,} bytes)")
        print(f"  status: {'PASS' if res['ok'] else 'FAIL'}")
        print(f"  paragraphs: {res.get('paragraphs', 0)} | words≈{res.get('words_approx', 0)} | H1: {res.get('heading1_count', 0)}")
        print(f"  tables: {len(res.get('tables', []))} {res.get('tables', [])} | media: {res.get('media', [])}")
        print(f"  footnotes: defined={res.get('footnotes_defined', 0)} refs={res.get('footnote_refs', 0)} unique={res.get('footnotes_unique', 0)}")
        for e in res["errors"]:
            print("  ERROR:", e)
        for w in res["warnings"]:
            print("  WARN:", w)
    sys.exit(0 if res["ok"] else 1)

if __name__ == "__main__":
    main()
