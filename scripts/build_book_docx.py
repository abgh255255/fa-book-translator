#!/usr/bin/env python3
"""Build a Persian RTL book DOCX with real Word footnotes (v4).

Usage: python build_book_docx.py input.json output.docx
Requires: python-docx, lxml
Supports trim presets: raqei (default), roghi, vaziri, a5, b5, a4, 6x9, letter.
Supports block types: heading2, heading3, paragraph, quote, bullet, number,
caption, table_note, box_lead, box_text, code, math, table, image, figure, page_break.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from lxml import etree

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

# (width_cm, height_cm, top_cm, bottom_cm, left_outer_cm, right_inner_cm)
PAGE_PRESETS: dict[str, tuple[float, float, float, float, float, float]] = {
    "raqei": (14.8, 21.0, 2.0, 2.0, 1.8, 2.2),
    "roghi": (14.5, 21.5, 1.7, 1.7, 1.5, 2.0),
    "vaziri": (17.0, 24.0, 2.0, 2.0, 1.8, 2.4),
    "b5": (17.6, 25.0, 2.0, 2.0, 1.8, 2.4),
    "a5": (14.8, 21.0, 1.8, 1.8, 1.6, 2.0),
    "6x9": (15.24, 22.86, 1.9, 1.9, 1.6, 2.2),
    "a4": (21.0, 29.7, 2.2, 2.2, 2.0, 2.5),
    "letter": (21.59, 27.94, 2.2, 2.2, 2.0, 2.4),
}


def set_rtl(paragraph, rtl: bool = True, align=None) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    bidi = pPr.find(qn("w:bidi"))
    if bidi is None:
        bidi = OxmlElement("w:bidi")
        pPr.append(bidi)
    bidi.set(qn("w:val"), "1" if rtl else "0")
    if align is not None:
        paragraph.alignment = align
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if rtl else WD_ALIGN_PARAGRAPH.LEFT


def set_run_font(run, name: str, size: float | None = None, bold: bool | None = None, rtl: bool = True) -> None:
    run.font.name = name
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.rFonts
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for key in ("ascii", "hAnsi", "cs", "eastAsia"):
        rFonts.set(qn("w:" + key), name)
    if size:
        half_pts = str(int(round(size * 2)))
        for tag in ("w:sz", "w:szCs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                rPr.append(el)
            el.set(qn("w:val"), half_pts)
    if bold is not None:
        run.bold = bold
    rtl_el = rPr.find(qn("w:rtl"))
    if rtl_el is None:
        rtl_el = OxmlElement("w:rtl")
        rPr.append(rtl_el)
    rtl_el.set(qn("w:val"), "1" if rtl else "0")


def add_field(run, instruction: str) -> None:
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, separate, text, end])


def add_toc(paragraph) -> None:
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), 'TOC \\o "1-3" \\h \\z \\u')
    rr = OxmlElement("w:r")
    tt = OxmlElement("w:t")
    tt.text = "برای به‌روزرسانی فهرست مطالب در Word کلیک راست و Update Field را انتخاب کنید."
    rr.append(tt)
    fld.append(rr)
    paragraph._p.append(fld)


def patch_footnotes(docx_path: Path, notes: list[dict], font_name: str) -> None:
    if not notes:
        return
    tmp = docx_path.with_suffix(".patched.docx")
    with zipfile.ZipFile(docx_path, "r") as zin:
        files = {n: zin.read(n) for n in zin.namelist()}

    parser = etree.XMLParser(remove_blank_text=False)
    doc = etree.fromstring(files["word/document.xml"], parser)
    body = doc.find(f".//{{{NS}}}body")
    all_paras = body.findall(f".//{{{NS}}}p")

    footroot = etree.Element(f"{{{NS}}}footnotes", nsmap={"w": NS})
    for fid, tp in (("-1", "separator"), ("0", "continuationSeparator")):
        el = etree.SubElement(footroot, f"{{{NS}}}footnote")
        el.set(f"{{{NS}}}type", tp)
        el.set(f"{{{NS}}}id", fid)
        p = etree.SubElement(el, f"{{{NS}}}p")
        r = etree.SubElement(p, f"{{{NS}}}r")
        etree.SubElement(r, f"{{{NS}}}{tp}")

    for idx, item in enumerate(notes, 1):
        anchor = item["anchor"]
        note_text = item["note"]
        target = None
        for p_el in all_paras:
            if anchor in "".join(p_el.itertext()):
                for r_el in p_el.findall(f".//{{{NS}}}r"):
                    texts = r_el.findall(f".//{{{NS}}}t")
                    if anchor in "".join(t.text or "" for t in texts):
                        target = p_el
                        break
            if target is not None:
                break
        if target is None:
            raise ValueError(f"Footnote anchor not found in a single Word run: {anchor!r}. Keep each anchor in one run.")

        found = False
        for r_el in target.findall(f".//{{{NS}}}r"):
            for t_el in r_el.findall(f".//{{{NS}}}t"):
                txt = t_el.text or ""
                if anchor in txt:
                    before, after = txt.split(anchor, 1)
                    t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    t_el.text = before + anchor

                    ref_run = etree.Element(f"{{{NS}}}r")
                    rpr = etree.SubElement(ref_run, f"{{{NS}}}rPr")
                    va = etree.SubElement(rpr, f"{{{NS}}}vertAlign")
                    va.set(f"{{{NS}}}val", "superscript")
                    ref = etree.SubElement(ref_run, f"{{{NS}}}footnoteReference")
                    ref.set(f"{{{NS}}}id", str(idx))
                    r_el.addnext(ref_run)

                    if after:
                        after_run = etree.Element(f"{{{NS}}}r")
                        orig_rpr = r_el.find(f"{{{NS}}}rPr")
                        if orig_rpr is not None:
                            after_run.append(copy.deepcopy(orig_rpr))
                        at = etree.SubElement(after_run, f"{{{NS}}}t")
                        at.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        at.text = after
                        ref_run.addnext(after_run)
                    found = True
                    break
            if found:
                break
        if not found:
            raise ValueError(f"Could not place footnote marker for {anchor!r}")

        fn = etree.SubElement(footroot, f"{{{NS}}}footnote")
        fn.set(f"{{{NS}}}id", str(idx))
        fp = etree.SubElement(fn, f"{{{NS}}}p")
        ppr = etree.SubElement(fp, f"{{{NS}}}pPr")
        bidi = etree.SubElement(ppr, f"{{{NS}}}bidi")
        bidi.set(f"{{{NS}}}val", "0")
        jc = etree.SubElement(ppr, f"{{{NS}}}jc")
        jc.set(f"{{{NS}}}val", "left")

        # Footnote number reference inside footnote paragraph
        nr = etree.SubElement(fp, f"{{{NS}}}r")
        nrpr = etree.SubElement(nr, f"{{{NS}}}rPr")
        nva = etree.SubElement(nrpr, f"{{{NS}}}vertAlign")
        nva.set(f"{{{NS}}}val", "superscript")
        etree.SubElement(nr, f"{{{NS}}}footnoteRef")

        fr = etree.SubElement(fp, f"{{{NS}}}r")
        frr = etree.SubElement(fr, f"{{{NS}}}rPr")
        fonts = etree.SubElement(frr, f"{{{NS}}}rFonts")
        for k in ("ascii", "hAnsi", "cs"):
            fonts.set(f"{{{NS}}}{k}", font_name)
        for tag in ("sz", "szCs"):
            sz = etree.SubElement(frr, f"{{{NS}}}{tag}")
            sz.set(f"{{{NS}}}val", "18")
        rtl = etree.SubElement(frr, f"{{{NS}}}rtl")
        rtl.set(f"{{{NS}}}val", "0")
        ft = etree.SubElement(fr, f"{{{NS}}}t")
        ft.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        ft.text = " " + note_text

    files["word/document.xml"] = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
    files["word/footnotes.xml"] = etree.tostring(footroot, xml_declaration=True, encoding="UTF-8", standalone=True)

    rels = etree.fromstring(files["word/_rels/document.xml.rels"], parser)
    if not any(r.get("Type", "").endswith("/footnotes") for r in rels):
        existing = [
            int(x.get("Id", "rId0")[3:])
            for x in rels
            if x.get("Id", "").startswith("rId") and x.get("Id", "")[3:].isdigit()
        ]
        rid = "rId" + str(max(existing or [0]) + 1)
        rel = etree.SubElement(rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rid)
        rel.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes")
        rel.set("Target", "footnotes.xml")
    files["word/_rels/document.xml.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    cts = etree.fromstring(files["[Content_Types].xml"], parser)
    if not any(x.get("PartName") == "/word/footnotes.xml" for x in cts):
        ov = etree.SubElement(cts, f"{{{CT_NS}}}Override")
        ov.set("PartName", "/word/footnotes.xml")
        ov.set("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml")
    files["[Content_Types].xml"] = etree.tostring(cts, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in files.items():
            zout.writestr(name, data)
    shutil.move(tmp, docx_path)


def main() -> None:
    if len(sys.argv) != 3:
        print("Usage: python build_book_docx.py input.json output.docx")
        sys.exit(2)

    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    font = data.get("font_name", "Vazirmatn")

    doc = Document()
    sec = doc.sections[0]
    size_key = str(data.get("page_size", "raqei")).lower()
    w_cm, h_cm, top_cm, bot_cm, left_cm, right_cm = PAGE_PRESETS.get(size_key, PAGE_PRESETS["raqei"])
    sec.page_width, sec.page_height = Cm(w_cm), Cm(h_cm)
    sec.top_margin, sec.bottom_margin = Cm(top_cm), Cm(bot_cm)
    sec.left_margin, sec.right_margin = Cm(left_cm), Cm(right_cm)
    sec.header_distance, sec.footer_distance = Cm(0.9), Cm(0.9)

    styles = doc.styles
    for nm in ("Normal", "Body Text"):
        st = styles[nm]
        st.font.name = font
        st.font.size = Pt(11.5)
        st.paragraph_format.line_spacing = 1.25
        st.paragraph_format.space_after = Pt(5)
    for nm, sz in (("Heading 1", 22), ("Heading 2", 16), ("Heading 3", 13)):
        st = styles[nm]
        st.font.name = font
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = RGBColor(31, 57, 79)
        st.paragraph_format.keep_with_next = True

    # Header / Footer
    hp = sec.header.paragraphs[0]
    set_rtl(hp)
    hr = hp.add_run(data.get("book_title", ""))
    set_run_font(hr, font, 8)
    fp = sec.footer.paragraphs[0]
    set_rtl(fp, align=WD_ALIGN_PARAGRAPH.CENTER)
    rr = fp.add_run("")
    add_field(rr, "PAGE")
    set_run_font(rr, font, 9)

    # Cover page
    p = doc.add_paragraph()
    set_rtl(p, align=WD_ALIGN_PARAGRAPH.CENTER)
    p.paragraph_format.space_before = Pt(110)
    r = p.add_run(data["book_title"])
    set_run_font(r, font, 25, True)
    if data.get("book_subtitle"):
        p = doc.add_paragraph()
        set_rtl(p, align=WD_ALIGN_PARAGRAPH.CENTER)
        r = p.add_run(data["book_subtitle"])
        set_run_font(r, font, 15)
    for key in ("author_line", "translator_line", "publisher_line", "edition_line"):
        if data.get(key):
            p = doc.add_paragraph()
            set_rtl(p, align=WD_ALIGN_PARAGRAPH.CENTER)
            p.paragraph_format.space_before = Pt(10)
            r = p.add_run(data[key])
            set_run_font(r, font, 11)
    doc.add_page_break()

    # TOC
    p = doc.add_paragraph("فهرست مطالب", style="Heading 1")
    set_rtl(p)
    p = doc.add_paragraph()
    set_rtl(p)
    add_toc(p)
    doc.add_page_break()

    for ci, chapter in enumerate(data["chapters"]):
        if ci:
            doc.add_page_break()
        p = doc.add_paragraph(chapter["title"], style="Heading 1")
        set_rtl(p)
        if chapter.get("source_pages"):
            p = doc.add_paragraph()
            set_rtl(p)
            r = p.add_run("صفحات مبدأ: " + chapter["source_pages"])
            set_run_font(r, font, 9)

        for block in chapter["blocks"]:
            typ = block["type"]
            txt = block.get("text", "")

            if typ == "page_break":
                doc.add_page_break()
                continue

            if typ == "table":
                rows = block.get("rows", [])
                if not rows:
                    continue
                cols = max(len(row) for row in rows)
                table = doc.add_table(rows=len(rows), cols=cols)
                table.style = "Table Grid"
                if block.get("rtl", True):
                    tblPr = table._tbl.tblPr
                    bidi = OxmlElement("w:bidiVisual")
                    bidi.set(qn("w:val"), "1")
                    tblPr.append(bidi)
                for ri, row in enumerate(rows):
                    r_trPr = table.rows[ri]._tr.get_or_add_trPr()
                    r_trPr.append(OxmlElement("w:cantSplit"))
                    for col_i, value in enumerate(row):
                        cell = table.cell(ri, col_i)
                        cell.text = str(value)
                        for cp in cell.paragraphs:
                            set_rtl(cp)
                            for cr in cp.runs:
                                set_run_font(cr, font, 9, ri == 0)
                trPr = table.rows[0]._tr.get_or_add_trPr()
                tblHeader = OxmlElement("w:tblHeader")
                tblHeader.set(qn("w:val"), "true")
                trPr.append(tblHeader)
                continue

            if typ in ("image", "figure"):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.add_run().add_picture(block["path"], width=Cm(float(block.get("width_cm", 11))))
                if block.get("caption") or block.get("text"):
                    cp = doc.add_paragraph()
                    set_rtl(cp, align=WD_ALIGN_PARAGRAPH.CENTER)
                    cr = cp.add_run(block.get("caption") or block.get("text", ""))
                    set_run_font(cr, font, 9)
                continue

            if typ == "code":
                p = doc.add_paragraph()
                set_rtl(p, rtl=False, align=WD_ALIGN_PARAGRAPH.LEFT)
                pPr = p._p.get_or_add_pPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "F3F6FA")
                pPr.append(shd)
                p.paragraph_format.left_indent = Cm(0.5)
                p.paragraph_format.right_indent = Cm(0.5)
                p.paragraph_format.line_spacing = 1.15
                r = p.add_run(txt)
                set_run_font(r, "DejaVu Sans Mono", 9.5, False, rtl=False)
                continue

            if typ == "math":
                p = doc.add_paragraph()
                set_rtl(p, rtl=False, align=WD_ALIGN_PARAGRAPH.CENTER)
                r = p.add_run(txt)
                set_run_font(r, "Cambria Math", 11, False, rtl=False)
                continue

            style = {"heading2": "Heading 2", "heading3": "Heading 3"}.get(typ)
            p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
            set_rtl(p)
            if typ == "quote":
                p.paragraph_format.left_indent = Cm(0.6)
                p.paragraph_format.right_indent = Cm(0.6)
            if typ == "bullet":
                p.style = "List Bullet"
            if typ == "number":
                p.style = "List Number"
            if typ in ("caption", "table_note"):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.space_after = Pt(6)
            if typ in ("box_lead", "box_text"):
                pPr = p._p.get_or_add_pPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "FBEBA6")
                pPr.append(shd)
                p.paragraph_format.left_indent = Cm(0.8)
                p.paragraph_format.right_indent = Cm(0.8)
                if typ == "box_lead":
                    p.paragraph_format.keep_with_next = True

            r = p.add_run(txt)
            set_run_font(
                r,
                font,
                10 if typ in ("caption", "table_note") else None,
                True if (typ.startswith("heading") or typ == "box_lead") else None,
            )

    doc.core_properties.title = data["book_title"]
    doc.save(out)
    patch_footnotes(out, data.get("footnotes", []), font)
    print(f"Created {out} ({out.stat().st_size:,} bytes, page_size={size_key})")


if __name__ == "__main__":
    main()
