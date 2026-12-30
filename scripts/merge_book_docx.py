#!/usr/bin/env python3
"""Merge per-chapter Persian RTL DOCX files into one unified Word manuscript.

Key features:
  - Preserves editable Word tables (w:tbl, tblHeader, cantSplit, bidiVisual)
  - Renumbers Word footnotes sequentially (1..N) across the ENTIRE book
  - Detects duplicate footnote texts and orphaned footnotes across chapters
  - Copies embedded images/media safely without relationship ID collisions
  - Adds an updatable global TOC field (TOC \\o "1-3" \\h \\z \\u)

Usage:
  python merge_book_docx.py manifest.json output.docx

manifest.json schema:
{
  "title": "عنوان کتاب",
  "subtitle": "زیرعنوان",
  "authors": "نام نویسندگان",
  "font_name": "Vazirmatn",
  "template": "02-chapter-01.docx",   // optional styling template
  "cover_footnotes": [],              // optional [{"text": "...", "note_id": 1}]
  "items": [
    {"type": "chapter", "path": "01-preface-introduction.docx", "start_element": 7},
    {"type": "divider", "label": "بخش ۱", "title": "عنوان بخش"},
    {"type": "chapter", "path": "02-chapter-01.docx", "start_element": 6}
  ],
  "glossary_json": "glossary_data.json" // optional {"intro":"...","entries":[{"en","fa","def_fa"}]}
}
"""
from __future__ import annotations
import json, shutil, sys, tempfile, zipfile
from copy import deepcopy
from pathlib import Path
from lxml import etree
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % NS
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

def make_p(text: str = "", font: str = "Vazirmatn", style: str | None = None, bidi: bool = True,
           before: int | None = None, after: int | None = None, jc: str = "both",
           bold: bool = False, sz_cs: int = 23, rtl: bool = True, page_break: bool = False):
    p = OxmlElement("w:p")
    pPr = OxmlElement("w:pPr")
    if style:
        el = OxmlElement("w:pStyle"); el.set(qn("w:val"), style); pPr.append(el)
    el = OxmlElement("w:bidi"); el.set(qn("w:val"), "1" if bidi else "0"); pPr.append(el)
    if before is not None or after is not None:
        sp = OxmlElement("w:spacing")
        if before is not None: sp.set(qn("w:before"), str(before))
        if after is not None: sp.set(qn("w:after"), str(after))
        pPr.append(sp)
    el = OxmlElement("w:jc"); el.set(qn("w:val"), jc); pPr.append(el)
    p.append(pPr)
    if page_break:
        r = OxmlElement("w:r"); br = OxmlElement("w:br"); br.set(qn("w:type"), "page"); r.append(br); p.append(r)
        return p
    if text:
        r = OxmlElement("w:r"); rPr = OxmlElement("w:rPr")
        rf = OxmlElement("w:rFonts")
        for k in ("ascii", "hAnsi", "cs", "eastAsia"): rf.set(qn("w:" + k), font)
        rPr.append(rf)
        if bold:
            rPr.append(OxmlElement("w:b")); rPr.append(OxmlElement("w:bCs"))
        sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(sz_cs))); rPr.append(sz)
        szc = OxmlElement("w:szCs"); szc.set(qn("w:val"), str(int(sz_cs))); rPr.append(szc)
        rl = OxmlElement("w:rtl"); rl.set(qn("w:val"), "1" if rtl else "0"); rPr.append(rl)
        r.append(rPr)
        t = OxmlElement("w:t"); t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t); p.append(r)
    return p

def merge(manifest_path: Path, output_path: Path) -> None:
    cfg = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    base_dir = manifest_path.parent
    font = cfg.get("font_name", "Vazirmatn")
    tmpl = cfg.get("template")
    doc = Document(str((base_dir / tmpl) if tmpl else "")) if tmpl else Document()
    body = doc.element.body
    sect_pr = deepcopy(body.find(qn("w:sectPr")))
    for child in list(body):
        body.remove(child)

    def append(el): body.append(el)

    # Cover
    append(make_p(cfg["title"], font=font, bidi=False, before=2400, after=200, jc="center", bold=True, sz_cs=52))
    if cfg.get("subtitle"):
        append(make_p(cfg["subtitle"], font=font, bidi=False, before=0, after=600, jc="center", sz_cs=34))
    if cfg.get("authors"):
        append(make_p(cfg["authors"], font=font, bidi=False, before=200, after=120, jc="center", sz_cs=26))
    append(make_p(page_break=True))

    # Global TOC
    append(make_p("فهرست مطالب", font=font, style="Heading1", bidi=True, before=60, after=180, jc="left", sz_cs=42))
    toc_p = OxmlElement("w:p")
    ppr = OxmlElement("w:pPr"); bi = OxmlElement("w:bidi"); bi.set(qn("w:val"), "1"); ppr.append(bi)
    jc = OxmlElement("w:jc"); jc.set(qn("w:val"), "left"); ppr.append(jc); toc_p.append(ppr)
    fld = OxmlElement("w:fldSimple"); fld.set(qn("w:instr"), 'TOC \\o "1-3" \\h \\z \\u')
    rr = OxmlElement("w:r"); tt = OxmlElement("w:t")
    tt.text = "برای به‌روزرسانی فهرست مطالب در Word کلیک راست و Update Field را انتخاب کنید."
    rr.append(tt); fld.append(rr); toc_p.append(fld)
    append(toc_p)

    global_footnotes: list[tuple[int, etree._Element, str]] = []
    seen_notes: dict[str, str] = {}
    duplicates: list[tuple[str, str, str]] = []
    orphans: list[tuple[str, str]] = []
    extra_media: list[tuple[str, bytes, str, str]] = []  # (zip_name, data, rel_id, rel_type)

    # First reserve rId counter from template doc rels after saving tmp later; collect per-chapter elements
    media_counter = 100
    for item in cfg.get("items", []):
        typ = item["type"]
        if typ == "divider":
            append(make_p(page_break=True))
            append(make_p(item["label"], font=font, style="Heading1", bidi=False, before=2400, after=160, jc="center", sz_cs=40))
            if item.get("title"):
                append(make_p(item["title"], font=font, bidi=False, before=0, after=0, jc="center", bold=True, sz_cs=36))
            continue

        ch_path = Path(item["path"])
        if not ch_path.is_absolute():
            ch_path = base_dir / ch_path
        start_idx = int(item.get("start_element", 0))
        append(make_p(page_break=True))

        with zipfile.ZipFile(ch_path, "r") as z:
            ch_doc = etree.fromstring(z.read("word/document.xml"))
            ch_body = ch_doc.find(W + "body")
            children = [c for c in ch_body if c.tag != W + "sectPr"][start_idx:]

            # Check which footnote IDs are ACTUALLY referenced in the copied slice
            referenced_old_ids = {r.get(W + "id") for el in children for r in el.iter(W + "footnoteReference")}
            fn_map: dict[str, str] = {}
            if "word/footnotes.xml" in z.namelist():
                ch_fn = etree.fromstring(z.read("word/footnotes.xml"))
                for f in ch_fn:
                    old_id = f.get(W + "id", "")
                    if not (old_id.isdigit() and int(old_id) > 0):
                        continue
                    nt = "".join(t.text or "" for t in f.iter(W + "t")).strip()
                    if old_id not in referenced_old_ids:
                        orphans.append((ch_path.name, nt))
                        continue
                    if nt.lower() in seen_notes:
                        duplicates.append((nt, seen_notes[nt.lower()], ch_path.name))
                    else:
                        seen_notes[nt.lower()] = ch_path.name
                    new_id = len(global_footnotes) + 1
                    f_clone = deepcopy(f)
                    f_clone.set(W + "id", str(new_id))
                    global_footnotes.append((new_id, f_clone, nt))
                    fn_map[old_id] = str(new_id)

            # Copy any embedded images referenced by r:embed inside copied elements
            ch_rels = {}
            if "word/_rels/document.xml.rels" in z.namelist():
                rt = etree.fromstring(z.read("word/_rels/document.xml.rels"))
                for rel in rt:
                    ch_rels[rel.get("Id")] = (rel.get("Type", ""), rel.get("Target", ""))
            embed_map: dict[str, str] = {}
            for el in children:
                clone = deepcopy(el)
                for ref in clone.iter(W + "footnoteReference"):
                    oid = ref.get(W + "id")
                    if oid in fn_map:
                        ref.set(W + "id", fn_map[oid])
                for blip in clone.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip"):
                    rid = blip.get(f"{{{R_NS}}}embed")
                    if rid and rid in ch_rels:
                        if rid not in embed_map:
                            rtype, target = ch_rels[rid]
                            ztarget = target.lstrip("/")
                            if not ztarget.startswith("word/"):
                                ztarget = "word/" + ztarget
                            if ztarget in z.namelist():
                                media_counter += 1
                                ext = Path(ztarget).suffix
                                new_mname = f"word/media/merged_{media_counter}{ext}"
                                new_rid = f"rIdM{media_counter}"
                                extra_media.append((new_mname, z.read(ztarget), new_rid, rtype))
                                embed_map[rid] = new_rid
                        if rid in embed_map:
                            blip.set(f"{{{R_NS}}}embed", embed_map[rid])
                append(clone)

    # Optional Glossary table from JSON
    if cfg.get("glossary_json"):
        gp = Path(cfg["glossary_json"])
        if not gp.is_absolute(): gp = base_dir / gp
        g = json.loads(gp.read_text(encoding="utf-8-sig"))
        append(make_p(page_break=True))
        append(make_p("واژه‌نامه", font=font, style="Heading1", bidi=True, before=60, after=140, jc="left", sz_cs=42))
        if g.get("intro"):
            append(make_p(g["intro"], font=font, bidi=True, before=60, after=140, jc="both", sz_cs=22))
        doc.element.body.append(sect_pr)
        tbl = doc.add_table(rows=1 + len(g["entries"]), cols=3)
        doc.element.body.remove(sect_pr)
        tblPr = tbl._tbl.tblPr
        tblPr.append(OxmlElement("w:bidiVisual"))
        tblW = OxmlElement("w:tblW"); tblW.set(qn("w:w"), "5000"); tblW.set(qn("w:type"), "pct"); tblPr.append(tblW)
        hdr_trPr = tbl.rows[0]._tr.get_or_add_trPr()
        hdr_trPr.append(OxmlElement("w:tblHeader")); hdr_trPr.append(OxmlElement("w:cantSplit"))
        for ci, ht in enumerate(["معادل فارسی", "اصطلاح انگلیسی", "تعریف"]):
            c = tbl.cell(0, ci)
            sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), "FBEBA6")
            c._tc.get_or_add_tcPr().append(sh)
            c._tc.remove(c.paragraphs[0]._p)
            c._tc.append(make_p(ht, font=font, bidi=True, before=40, after=40, jc="center", bold=True, sz_cs=20))
        for ri, e in enumerate(g["entries"]):
            trPr = tbl.rows[ri + 1]._tr.get_or_add_trPr(); trPr.append(OxmlElement("w:cantSplit"))
            for ci, (txt, is_b, is_rtl) in enumerate([(e["fa"], True, True), (e["en"], False, False), (e.get("def_fa", ""), False, True)]):
                c = tbl.cell(ri + 1, ci)
                c._tc.remove(c.paragraphs[0]._p)
                c._tc.append(make_p(txt, font=font, bidi=is_rtl, before=40, after=40, jc=("left" if not is_rtl else "both"), bold=is_b, sz_cs=(18 if ci == 2 else 19), rtl=is_rtl))

    append(sect_pr)
    doc.core_properties.title = cfg["title"]
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        doc.save(str(tmp))
        footroot = etree.Element(W + "footnotes", nsmap={"w": NS})
        for fid, tp in (("-1", "separator"), ("0", "continuationSeparator")):
            fn = etree.SubElement(footroot, W + "footnote"); fn.set(W + "type", tp); fn.set(W + "id", fid)
            fp = etree.SubElement(fn, W + "p"); fr = etree.SubElement(fp, W + "r"); etree.SubElement(fr, W + tp)
        for _, f_clone, _ in global_footnotes:
            footroot.append(f_clone)

        with zipfile.ZipFile(tmp, "r") as zin:
            files = {n: zin.read(n) for n in zin.namelist()}
        files["word/footnotes.xml"] = etree.tostring(footroot, xml_declaration=True, encoding="UTF-8", standalone=True)
        parser = etree.XMLParser(remove_blank_text=False)
        rels = etree.fromstring(files["word/_rels/document.xml.rels"], parser)
        if not any(r.get("Type", "").endswith("/footnotes") for r in rels):
            existing = [int(x.get("Id", "rId0")[3:]) for x in rels if x.get("Id", "").startswith("rId") and x.get("Id", "")[3:].isdigit()]
            rid = "rId" + str(max(existing or [0]) + 1)
            rel = etree.SubElement(rels, f"{{{REL_NS}}}Relationship")
            rel.set("Id", rid); rel.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"); rel.set("Target", "footnotes.xml")
        for mname, mdata, new_rid, rtype in extra_media:
            files[mname] = mdata
            rel = etree.SubElement(rels, f"{{{REL_NS}}}Relationship")
            rel.set("Id", new_rid); rel.set("Type", rtype); rel.set("Target", mname.replace("word/", ""))
        files["word/_rels/document.xml.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)
        cts = etree.fromstring(files["[Content_Types].xml"], parser)
        if not any(x.get("PartName") == "/word/footnotes.xml" for x in cts):
            ov = etree.SubElement(cts, f"{{{CT_NS}}}Override")
            ov.set("PartName", "/word/footnotes.xml")
            ov.set("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml")
        files["[Content_Types].xml"] = etree.tostring(cts, xml_declaration=True, encoding="UTF-8", standalone=True)
        files.pop("docProps/thumbnail.jpeg", None)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for name, data in files.items():
                zout.writestr(name, data)
    finally:
        tmp.unlink(missing_ok=True)

    print(f"Merged {output_path} ({output_path.stat().st_size:,} bytes) | footnotes: {len(global_footnotes)} | media added: {len(extra_media)}")
    if duplicates:
        print(f"WARNING: {len(duplicates)} duplicate footnote(s) detected: {duplicates[:10]}")
    if orphans:
        print(f"WARNING: {len(orphans)} orphaned footnote(s) skipped (not in sliced body range): {orphans[:10]}")

def main() -> None:
    if len(sys.argv) != 3:
        print("Usage: python merge_book_docx.py manifest.json output.docx")
        sys.exit(2)
    merge(Path(sys.argv[1]), Path(sys.argv[2]))

if __name__ == "__main__":
    main()
