#!/usr/bin/env python3
"""Create and maintain a long-book Persian translation project, TM, and progress ledgers (v4)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

CSV_HEADERS = {
    "source-map.csv": ["unit_id", "chapter", "section", "pdf_page", "printed_page", "element_type", "status", "notes"],
    "progress.csv": [
        "unit_id", "chapter", "section", "source_pages", "status",
        "translated_at", "edited_at", "source_checked_at", "merged_at", "notes",
    ],
    "term-ledger.csv": ["term_en", "term_fa", "tier", "first_location", "footnote_added", "approved"],
    "name-ledger.csv": ["name_fa", "name_en", "first_location", "footnote_added", "verified"],
    "figure-ledger.csv": [
        "figure_id", "chapter", "source_page", "source_title", "translated_title",
        "labels_translated", "redraw_source", "rendered_file", "status", "qa_notes",
    ],
    "table-ledger.csv": [
        "table_id", "chapter", "source_page", "source_title", "translated_title",
        "rows_source", "rows_output", "editable_word_table", "status", "qa_notes",
    ],
    "issues.csv": ["issue_id", "unit_id", "page", "issue_type", "description", "resolution", "status"],
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append_csv(path: Path, row: dict, headers: list[str]) -> None:
    exists = path.exists()
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        if not exists:
            w.writeheader()
        w.writerow(row)


def init_project(args: argparse.Namespace) -> None:
    root = Path(args.directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for d in [
        "source", "extracted", "translated", "translated_tts",
        "figures/source", "figures/rendered", "tables",
        "epub_config", "build", "output", "reports",
    ]:
        (root / d).mkdir(parents=True, exist_ok=True)

    meta = {
        "title": args.title,
        "created_at": now(),
        "version": "4.0",
        "domain_profile": args.profile,
        "default_language": "fa",
        "source_language": "en",
        "page_size": args.page_size,
        "footnote_scope": args.footnote_scope,
        "formats": ["docx", "epub", "pdf", "audiobook_epub"],
        "workflow": ["extracted", "translated", "edited", "source_checked", "merged"],
    }
    (root / "project.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    for name, headers in CSV_HEADERS.items():
        path = root / name
        if not path.exists():
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerow(headers)

    for name in ["translation-memory.jsonl", "alignment.jsonl"]:
        (root / name).touch(exist_ok=True)

    rules_file = root / "book_rules.json"
    if not rules_file.exists():
        rules_file.write_text(
            json.dumps({"forbidden": {}, "warnings": {}, "tts_allow_parens": []}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"Initialized project: {root} (profile={args.profile}, page_size={args.page_size})")


def add_memory(args: argparse.Namespace) -> None:
    root = Path(args.directory)
    path = root / "translation-memory.jsonl"
    key = hashlib.sha256(args.source.strip().encode("utf-8")).hexdigest()
    rec = {
        "id": key[:16],
        "source": args.source,
        "translation": args.translation,
        "context": args.context or "",
        "terms": args.terms or [],
        "status": "edited_and_source_checked",
        "created_at": now(),
    }
    old = []
    if path.exists():
        old = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    match = next((x for x in old if x.get("id") == rec["id"]), None)
    if match and not args.replace:
        raise SystemExit("Exact source already exists in translation memory. Use --replace to update it.")
    if match:
        old = [x for x in old if x.get("id") != rec["id"]]
    old.append(rec)
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in old), encoding="utf-8")
    print(f"Saved approved translation memory item {rec['id']}")


def add_alignment(args: argparse.Namespace) -> None:
    root = Path(args.directory)
    path = root / "alignment.jsonl"
    rec = {
        "unit_id": args.unit_id,
        "chapter": args.chapter,
        "source_page": args.source_page,
        "element_type": args.element_type,
        "source": args.source,
        "translation": args.translation,
        "status": args.status,
        "qa_notes": args.qa_notes or "",
        "updated_at": now(),
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"Saved alignment: {args.unit_id}")


def add_progress(args: argparse.Namespace) -> None:
    root = Path(args.directory)
    row = {
        "unit_id": args.unit_id,
        "chapter": args.chapter,
        "section": args.section,
        "source_pages": args.source_pages,
        "status": args.status,
        "notes": args.notes or "",
    }
    stamp = now()
    field = {
        "translated": "translated_at",
        "edited": "edited_at",
        "source_checked": "source_checked_at",
        "merged": "merged_at",
    }.get(args.status)
    if field:
        row[field] = stamp
    append_csv(root / "progress.csv", row, CSV_HEADERS["progress.csv"])
    print(f"Updated progress record: {args.unit_id} -> {args.status}")


def add_visual(args: argparse.Namespace) -> None:
    root = Path(args.directory)
    if args.kind == "figure":
        headers = CSV_HEADERS["figure-ledger.csv"]
        path = root / "figure-ledger.csv"
        row = {
            "figure_id": args.item_id,
            "chapter": args.chapter,
            "source_page": args.source_page,
            "source_title": args.source_title,
            "translated_title": args.translated_title,
            "labels_translated": args.labels_translated,
            "redraw_source": args.source_file,
            "rendered_file": args.rendered_file,
            "status": args.status,
            "qa_notes": args.notes or "",
        }
    else:
        headers = CSV_HEADERS["table-ledger.csv"]
        path = root / "table-ledger.csv"
        row = {
            "table_id": args.item_id,
            "chapter": args.chapter,
            "source_page": args.source_page,
            "source_title": args.source_title,
            "translated_title": args.translated_title,
            "rows_source": args.rows_source,
            "rows_output": args.rows_output,
            "editable_word_table": args.editable,
            "status": args.status,
            "qa_notes": args.notes or "",
        }
    append_csv(path, row, headers)
    print(f"Recorded {args.kind}: {args.item_id}")


def report(args: argparse.Namespace) -> None:
    root = Path(args.directory)
    meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
    print(
        f"PROJECT: {meta.get('title', '(untitled)')} "
        f"[profile={meta.get('domain_profile', 'general')}, page_size={meta.get('page_size', 'raqei')}, v{meta.get('version', '2.0')}]"
    )
    for name in ["progress.csv", "term-ledger.csv", "name-ledger.csv", "figure-ledger.csv", "table-ledger.csv", "issues.csv"]:
        p = root / name
        rows = list(csv.DictReader(p.open(encoding="utf-8-sig"))) if p.exists() else []
        print(f"\n{name}: {len(rows)} records")
        if name == "progress.csv":
            counts: dict[str, int] = {}
            for row in rows:
                st = row.get("status", "unknown")
                counts[st] = counts.get(st, 0) + 1
            for k, v in sorted(counts.items()):
                print(f"  {k}: {v}")
        elif name in ("figure-ledger.csv", "table-ledger.csv", "issues.csv"):
            for row in rows:
                if row.get("status", "").lower() not in ("complete", "reviewed", "resolved", "merged"):
                    print("  pending:", row)
    tm = root / "translation-memory.jsonl"
    al = root / "alignment.jsonl"
    print("\nTranslation memory entries:", sum(1 for x in tm.open(encoding="utf-8") if x.strip()) if tm.exists() else 0)
    print("Alignment entries:", sum(1 for x in al.open(encoding="utf-8") if x.strip()) if al.exists() else 0)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("init")
    a.add_argument("directory")
    a.add_argument("--title", required=True)
    a.add_argument("--profile", choices=["general", "academic", "ai", "biomedical"], default="general")
    a.add_argument("--page-size", default="raqei")
    a.add_argument("--footnote-scope", choices=["whole_book", "per_chapter"], default="whole_book")
    a.set_defaults(func=init_project)

    a = sub.add_parser("add-memory")
    a.add_argument("directory")
    a.add_argument("--source", required=True)
    a.add_argument("--translation", required=True)
    a.add_argument("--context")
    a.add_argument("--terms", nargs="*")
    a.add_argument("--replace", action="store_true")
    a.set_defaults(func=add_memory)

    a = sub.add_parser("add-alignment")
    a.add_argument("directory")
    a.add_argument("--unit-id", required=True)
    a.add_argument("--chapter", default="")
    a.add_argument("--source-page", default="")
    a.add_argument("--element-type", default="paragraph")
    a.add_argument("--source", required=True)
    a.add_argument("--translation", required=True)
    a.add_argument("--status", default="source_checked")
    a.add_argument("--qa-notes")
    a.set_defaults(func=add_alignment)

    a = sub.add_parser("add-progress")
    a.add_argument("directory")
    a.add_argument("--unit-id", required=True)
    a.add_argument("--chapter", default="")
    a.add_argument("--section", default="")
    a.add_argument("--source-pages", default="")
    a.add_argument(
        "--status",
        choices=["extracted", "translated", "edited", "source_checked", "reviewed", "merged", "blocked"],
        required=True,
    )
    a.add_argument("--notes")
    a.set_defaults(func=add_progress)

    a = sub.add_parser("add-visual")
    a.add_argument("directory")
    a.add_argument("--kind", choices=["figure", "table"], required=True)
    a.add_argument("--item-id", required=True)
    a.add_argument("--chapter", default="")
    a.add_argument("--source-page", default="")
    a.add_argument("--source-title", default="")
    a.add_argument("--translated-title", default="")
    a.add_argument("--labels-translated", default="")
    a.add_argument("--source-file", default="")
    a.add_argument("--rendered-file", default="")
    a.add_argument("--rows-source", default="")
    a.add_argument("--rows-output", default="")
    a.add_argument("--editable", default="yes")
    a.add_argument("--status", default="in_progress")
    a.add_argument("--notes")
    a.set_defaults(func=add_visual)

    a = sub.add_parser("report")
    a.add_argument("directory")
    a.set_defaults(func=report)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
