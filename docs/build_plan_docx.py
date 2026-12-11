# -*- coding: utf-8 -*-
"""Build the implementation plan DOCX for the skill retrieval mechanism."""

from __future__ import annotations

import os
import re
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
IMG = sys.argv[2] if len(sys.argv) > 2 else os.path.join(OUT_DIR, "arch.png")

BODY_EA = "宋体"
BODY_ASCII = "Times New Roman"
HEAD_EA = "微软雅黑"
HEAD_ASCII = "Microsoft YaHei"
MONO = "Consolas"

C_DARK = RGBColor(0x1F, 0x4E, 0x79)
C_MID = RGBColor(0x2E, 0x5C, 0x8A)
C_GREY = RGBColor(0x59, 0x59, 0x59)
C_LIGHT = RGBColor(0x80, 0x80, 0x80)

FIGURE_NO = [0]
TABLE_NO = [0]

# --------------------------------------------------------------- font helpers


def _rfonts(rpr, ascii_name, ea_name):
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), ascii_name)
    rfonts.set(qn("w:hAnsi"), ascii_name)
    rfonts.set(qn("w:eastAsia"), ea_name)


def fmt_run(run, ea=BODY_EA, ascii_name=BODY_ASCII, size=12, bold=False, color=None, italic=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.name = ascii_name
    _rfonts(run._element.get_or_add_rPr(), ascii_name, ea)
    if color is not None:
        run.font.color.rgb = color
    return run


def style_font(style, ea, ascii_name, size, bold=False, color=None):
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.name = ascii_name
    _rfonts(style.element.get_or_add_rPr(), ascii_name, ea)
    if color is not None:
        style.font.color.rgb = color


# --------------------------------------------------------------- doc scaffold

doc = Document()

sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
sec.top_margin, sec.bottom_margin = Cm(2.54), Cm(2.54)
sec.left_margin, sec.right_margin = Cm(2.5), Cm(2.5)
sec.header_distance, sec.footer_distance = Cm(1.5), Cm(1.5)

normal = doc.styles["Normal"]
style_font(normal, BODY_EA, BODY_ASCII, 12)
normal.paragraph_format.line_spacing = 1.5
normal.paragraph_format.space_before = Pt(0)
normal.paragraph_format.space_after = Pt(0)

for name, size, before, after, color, ea in (
    ("Heading 1", 16, 18, 10, C_DARK, HEAD_EA),
    ("Heading 2", 14, 12, 6, C_DARK, HEAD_EA),
    ("Heading 3", 12, 10, 4, C_MID, HEAD_EA),
):
    st = doc.styles[name]
    style_font(st, ea, HEAD_ASCII, size, bold=True, color=color)
    st.paragraph_format.space_before = Pt(before)
    st.paragraph_format.space_after = Pt(after)
    st.paragraph_format.line_spacing = 1.3
    st.paragraph_format.keep_with_next = True
    st.paragraph_format.first_line_indent = Cm(0)

props = doc.core_properties
props.title = "技能/MCP 工具精准检索机制实施方案"
props.subject = "政企质量评估数据与指标平台 · 技能精准命中"
props.author = "政企质量评估项目组"
props.keywords = "技能检索;术语库;指标实体库;MCP;RRF"
props.comments = "V1.0"


def shade(element, fill):
    pPr = element.get_or_add_pPr() if hasattr(element, "get_or_add_pPr") else element
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pPr.append(shd)


def para_border(p, color="BFCFE0", sz=6, edges=("bottom",), space=4):
    pPr = p._p.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None:
        pBdr = OxmlElement("w:pBdr")
        pPr.append(pBdr)
    for edge in edges:
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:space"), str(space))
        el.set(qn("w:color"), color)
        pBdr.append(el)


def indent_first(p, chars=200):
    p.paragraph_format.first_line_indent = Cm(0.85)
    pPr = p._p.get_or_add_pPr()
    ind = pPr.find(qn("w:ind"))
    if ind is not None:
        ind.set(qn("w:firstLineChars"), str(chars))


def h1(text, pb=False):
    p = doc.add_paragraph(text, style="Heading 1")
    for r in p.runs:
        fmt_run(r, HEAD_EA, HEAD_ASCII, 16, True, C_DARK)
    para_border(p, "BFCFE0", 8, ("bottom",), 4)
    if pb:
        p.paragraph_format.page_break_before = True
    return p


def h2(text):
    p = doc.add_paragraph(text, style="Heading 2")
    for r in p.runs:
        fmt_run(r, HEAD_EA, HEAD_ASCII, 14, True, C_DARK)
    return p


def h3(text):
    p = doc.add_paragraph(text, style="Heading 3")
    for r in p.runs:
        fmt_run(r, HEAD_EA, HEAD_ASCII, 12, True, C_MID)
    return p


def p(text, indent=True, size=12, space_after=3, color=None, bold=False, align=None):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(space_after)
    par.paragraph_format.line_spacing = 1.5
    if indent:
        indent_first(par)
    if align is not None:
        par.alignment = align
    fmt_run(par.add_run(text), BODY_EA, BODY_ASCII, size, bold, color)
    return par


def bullet(text, size=12, level=0):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.85 + level * 0.6)
    par.paragraph_format.first_line_indent = Cm(-0.45)
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(2)
    par.paragraph_format.line_spacing = 1.5
    fmt_run(par.add_run("▪ " if level == 0 else "· "), BODY_EA, BODY_ASCII, size, False, C_DARK)
    fmt_run(par.add_run(text), BODY_EA, BODY_ASCII, size)
    return par


def code(text, size=9):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.6)
    par.paragraph_format.right_indent = Cm(0.3)
    par.paragraph_format.space_before = Pt(5)
    par.paragraph_format.space_after = Pt(7)
    par.paragraph_format.line_spacing = 1.0
    shade(par._p, "F5F7FA")
    para_border(par, "4A6E96", 12, ("left",), 6)
    run = par.add_run(text)
    fmt_run(run, MONO, MONO, size, False, RGBColor(0x1A, 0x1A, 0x1A))
    run.font.name = MONO
    _rfonts(run._element.get_or_add_rPr(), MONO, MONO)
    return par


def note(title, text, fill="FFF8E8", bar="E0A030"):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.6)
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(8)
    par.paragraph_format.line_spacing = 1.4
    shade(par._p, fill)
    para_border(par, bar, 18, ("left",), 8)
    fmt_run(par.add_run(f"{title}　"), BODY_EA, HEAD_ASCII, 10.5, True, RGBColor(0x8A, 0x5A, 0x00))
    fmt_run(par.add_run(text), BODY_EA, BODY_ASCII, 10.5)
    return par


# --------------------------------------------------------------- tables


def _set_cell_text(cell, text, size=9, bold=False, color=None, align=None, ea=BODY_EA, ascii_name=BODY_ASCII):
    cell.text = ""
    lines = str(text).split("\n")
    first = True
    for line in lines:
        par = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        par.paragraph_format.space_before = Pt(1.5)
        par.paragraph_format.space_after = Pt(1.5)
        par.paragraph_format.line_spacing = 1.15
        par.paragraph_format.first_line_indent = Cm(0)
        if align is not None:
            par.alignment = align
        fmt_run(par.add_run(line), ea, ascii_name, size, bold, color)


def apply_widths(tbl, widths):
    tblPr = tbl._tbl.tblPr
    for el in tblPr.findall(qn("w:tblW")):
        tblPr.remove(el)
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(int(sum(widths) * 567)))
    tblW.set(qn("w:type"), "dxa")
    tblPr.insert_element_before(
        tblW, "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders",
        "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
        "w:tblCaption", "w:tblDescription",
    )
    grid = tbl._tbl.tblGrid
    if grid is not None:
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(widths):
                gc.set(qn("w:w"), str(int(widths[i] * 567)))
    for i, w in enumerate(widths):
        tbl.columns[i].width = Cm(w)
    for row in tbl.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)


def table(caption, headers, rows, widths, center_cols=(), size=9, header_size=9, note_text=None):
    TABLE_NO[0] += 1
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_before = Pt(9)
    cap.paragraph_format.space_after = Pt(4)
    cap.paragraph_format.keep_with_next = True
    fmt_run(cap.add_run(f"表 {TABLE_NO[0]}　{caption}"), HEAD_EA, HEAD_ASCII, 10.5, True, C_DARK)

    total = sum(widths)
    if total > 16.0:
        widths = [w * 16.0 / total for w in widths]

    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tblPr = tbl._tbl.tblPr

    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "B4C6E7")
        borders.append(el)
    tblPr.insert_element_before(
        borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
        "w:tblCaption", "w:tblDescription",
    )

    mar = OxmlElement("w:tblCellMar")
    for side, w in (("top", 40), ("left", 85), ("bottom", 40), ("right", 85)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(w))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblPr.insert_element_before(mar, "w:tblLook", "w:tblCaption", "w:tblDescription")

    apply_widths(tbl, widths)

    # header
    hdr = tbl.rows[0]
    trPr = hdr._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))
    trPr.append(OxmlElement("w:cantSplit"))
    for i, text in enumerate(headers):
        cell = hdr.cells[i]
        cell.width = Cm(widths[i])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "1F4E79")
        tcPr.append(shd)
        _set_cell_text(cell, text, header_size, True, RGBColor(0xFF, 0xFF, 0xFF), WD_ALIGN_PARAGRAPH.CENTER, HEAD_EA, HEAD_ASCII)

    for r, row in enumerate(rows, start=1):
        tr = tbl.rows[r]
        tr._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for c, text in enumerate(row):
            cell = tr.cells[c]
            cell.width = Cm(widths[c])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if r % 2 == 0:
                tcPr = cell._tc.get_or_add_tcPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "F3F7FC")
                tcPr.append(shd)
            align = WD_ALIGN_PARAGRAPH.CENTER if c in center_cols else None
            _set_cell_text(cell, text, size, False, None, align)

    if note_text:
        n = doc.add_paragraph()
        n.paragraph_format.space_before = Pt(3)
        n.paragraph_format.space_after = Pt(8)
        n.paragraph_format.line_spacing = 1.3
        fmt_run(n.add_run(note_text), BODY_EA, BODY_ASCII, 8.5, False, C_LIGHT)
    else:
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(4)
        spacer.paragraph_format.line_spacing = 1.0
        fmt_run(spacer.add_run(""), BODY_EA, BODY_ASCII, 6)
    return tbl


def figure(path, caption, width=16.0):
    FIGURE_NO[0] += 1
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(3)
    par.add_run().add_picture(path, width=Cm(width))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_after = Pt(10)
    fmt_run(cap.add_run(f"图 {FIGURE_NO[0]}　{caption}"), HEAD_EA, HEAD_ASCII, 9.5, False, C_GREY)


# --------------------------------------------------------------- header/footer


def build_header(section):
    section.header.is_linked_to_previous = False
    hp = section.header.paragraphs[0]
    hp.text = ""
    hp.paragraph_format.tab_stops.add_tab_stop(Cm(16.0), WD_TAB_ALIGNMENT.RIGHT)
    hp.paragraph_format.space_after = Pt(4)
    fmt_run(hp.add_run("政企质量评估数据与指标平台　|　技能精准检索机制实施方案"), BODY_EA, BODY_ASCII, 9, False, C_GREY)
    fmt_run(hp.add_run("\tV1.0"), BODY_EA, BODY_ASCII, 9, False, C_GREY)
    para_border(hp, "BFCFE0", 6, ("bottom",), 4)


def build_footer(section):
    section.footer.is_linked_to_previous = False
    fp = section.footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt_run(fp.add_run("— "), BODY_EA, BODY_ASCII, 9.5, False, C_GREY)
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    _rfonts(rPr, BODY_ASCII, BODY_EA)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "19")
    rPr.append(sz)
    r.append(rPr)
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    fp._p.append(fld)
    fmt_run(fp.add_run(" —"), BODY_EA, BODY_ASCII, 9.5, False, C_GREY)


def set_page_numbering(section, fmt, start=1):
    sectPr = section._sectPr
    for el in sectPr.findall(qn("w:pgNumType")):
        sectPr.remove(el)
    el = OxmlElement("w:pgNumType")
    el.set(qn("w:fmt"), fmt)
    el.set(qn("w:start"), str(start))
    sectPr.insert_element_before(
        el,
        "w:cols", "w:formProt", "w:vAlign", "w:noEndnote",
        "w:titlePg", "w:textDirection", "w:bidi", "w:rtlGutter",
        "w:docGrid", "w:printerSettings",
    )


def page_break():
    par = doc.add_paragraph()
    par.paragraph_format.space_after = Pt(0)
    par.add_run().add_break(WD_BREAK.PAGE)


# --------------------------------------------------------------- cover

for _ in range(3):
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(0)

eyebrow = doc.add_paragraph()
eyebrow.alignment = WD_ALIGN_PARAGRAPH.CENTER
eyebrow.paragraph_format.space_after = Pt(6)
fmt_run(eyebrow.add_run("政企质量评估数据与指标平台"), HEAD_EA, HEAD_ASCII, 12, False, C_GREY)

sub = doc.add_paragraph()
sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
sub.paragraph_format.space_after = Pt(30)
fmt_run(sub.add_run("技 能 治 理 专 项"), HEAD_EA, HEAD_ASCII, 12, False, C_GREY)

title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
title.paragraph_format.space_after = Pt(8)
fmt_run(title.add_run("技能 / MCP 工具精准检索机制"), HEAD_EA, HEAD_ASCII, 30, True, C_DARK)

title2 = doc.add_paragraph()
title2.alignment = WD_ALIGN_PARAGRAPH.CENTER
title2.paragraph_format.space_after = Pt(18)
fmt_run(title2.add_run("实 施 方 案"), HEAD_EA, HEAD_ASCII, 22, True, C_MID)

line = doc.add_paragraph()
line.alignment = WD_ALIGN_PARAGRAPH.CENTER
line.paragraph_format.space_after = Pt(16)
fmt_run(line.add_run("——  39 个技能如何被精准命中  ——"), HEAD_EA, HEAD_ASCII, 12, False, C_GREY)

for _ in range(4):
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(0)

info = [
    ("文档编号", "QA-SKILL-ROUTER-001"),
    ("文档版本", "V1.0"),
    ("文档状态", "评审稿"),
    ("编制单位", "政企质量评估项目组"),
    ("适用对象", "FDE 交付团队 / 平台研发 / 业务运营"),
    ("编制日期", "2026 年 12 月"),
]
tbl = doc.add_table(rows=len(info), cols=2)
tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
tbl.autofit = False
apply_widths(tbl, [3.4, 8.6])
for i, (k, v) in enumerate(info):
    row = tbl.rows[i]
    row.height = Cm(0.85)
    _set_cell_text(row.cells[0], k, 10.5, True, C_MID, WD_ALIGN_PARAGRAPH.RIGHT, HEAD_EA, HEAD_ASCII)
    _set_cell_text(row.cells[1], v, 10.5, False, RGBColor(0x40, 0x40, 0x40))
for i, row in enumerate(tbl.rows):
    for cell in row.cells:
        tcPr = cell._tc.get_or_add_tcPr()
        borders = OxmlElement("w:tcBorders")
        for edge in ("top", "left", "right"):
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), "nil")
            borders.append(el)
        el = OxmlElement("w:bottom")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:color"), "BFCFE0")
        borders.append(el)
        tcPr.append(borders)

# --------------------------------------------------------------- TOC section

sec_toc = doc.add_section(WD_SECTION.NEW_PAGE)
for s in (sec_toc,):
    s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    s.top_margin, s.bottom_margin = Cm(2.54), Cm(2.54)
    s.left_margin, s.right_margin = Cm(2.5), Cm(2.5)
build_header(sec_toc)
build_footer(sec_toc)
set_page_numbering(sec_toc, "lowerRoman", 1)

tp = doc.add_paragraph()
tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
tp.paragraph_format.space_before = Pt(6)
tp.paragraph_format.space_after = Pt(16)
fmt_run(tp.add_run("目　　录"), HEAD_EA, HEAD_ASCII, 18, True, C_DARK)

CONTENT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_content.py")
_src = open(CONTENT_PATH, encoding="utf-8").read()
_outline = re.findall(r'^h1\("([^"]+)"', _src, re.M)

toc_par = doc.add_paragraph()
toc_par.paragraph_format.space_after = Pt(0)
toc_par.paragraph_format.line_spacing = 1.0
r = toc_par.add_run()
_b = OxmlElement("w:fldChar")
_b.set(qn("w:fldCharType"), "begin")
r._r.append(_b)
_instr = OxmlElement("w:instrText")
_instr.set(qn("xml:space"), "preserve")
_instr.text = 'TOC \\o "1-1" \\h \\z \\u'
r._r.append(_instr)
_sep = OxmlElement("w:fldChar")
_sep.set(qn("w:fldCharType"), "separate")
r._r.append(_sep)
fmt_run(r, BODY_EA, BODY_ASCII, 10.5, False, C_DARK)

for _i, _title in enumerate(_outline):
    if _i == 0:
        entry = toc_par
    else:
        entry = doc.add_paragraph()
    entry.paragraph_format.space_before = Pt(0)
    entry.paragraph_format.space_after = Pt(0)
    entry.paragraph_format.line_spacing = 1.9
    entry.paragraph_format.first_line_indent = Cm(0)
    entry.paragraph_format.left_indent = Cm(0.2)
    fmt_run(entry.add_run(_title), BODY_EA, BODY_ASCII, 12, False, RGBColor(0x20, 0x20, 0x20))

_last = entry.add_run()
_e = OxmlElement("w:fldChar")
_e.set(qn("w:fldCharType"), "end")
_last._r.append(_e)
fmt_run(_last, BODY_EA, BODY_ASCII, 12)

settings = doc.settings.element
uf = OxmlElement("w:updateFields")
uf.set(qn("w:val"), "true")
settings.append(uf)

# --------------------------------------------------------------- body section

sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
sec_body.page_width, sec_body.page_height = Cm(21.0), Cm(29.7)
sec_body.top_margin, sec_body.bottom_margin = Cm(2.54), Cm(2.54)
sec_body.left_margin, sec_body.right_margin = Cm(2.5), Cm(2.5)
build_header(sec_body)
build_footer(sec_body)
set_page_numbering(sec_body, "decimal", 1)


exec(open(CONTENT_PATH, encoding="utf-8").read())

out = os.path.join(OUT_DIR, "技能MCP工具精准检索机制实施方案.docx")
doc.save(out)
print("saved", out)
