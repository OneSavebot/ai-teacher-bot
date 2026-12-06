import io
import os
from typing import List, Optional

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

FIXED_APPROVAL_LINES = [
    ("“TASDIQLAYMAN”", True),
    ("Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘", False),
    ("____________ A.Sadullayev", True),
    ("“___” ____________ 20___ yil", False),
]


def _set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_margins(cell, top=60, bottom=60, left=100, right=100) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _remove_table_borders(table) -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/><w:left w:val="none"/>'
        '<w:bottom w:val="none"/><w:right w:val="none"/>'
        '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)


def _set_table_borders(table, color: str = "444444", sz: int = 4) -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)


def _write_cell(
    cell,
    text: str,
    bold: bool = False,
    italic: bool = False,
    size: int = 10,
    align=WD_ALIGN_PARAGRAPH.LEFT,
    fill: Optional[str] = None,
) -> None:
    cell.text = ""
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    _set_cell_margins(cell)
    if fill:
        _set_cell_shading(cell, fill)

    lines = text.split("\n") if text else [""]
    for idx, line in enumerate(lines):
        p = cell.paragraphs[0] if idx == 0 else cell.add_paragraph()
        p.alignment = align
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(line)
        run.font.name = "Times New Roman"
        run.font.size = Pt(size)
        run.bold = bold
        run.italic = italic


def _add_heading(doc: Document, text: str, size: int = 12, align=WD_ALIGN_PARAGRAPH.LEFT) -> None:
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = True


def _add_body_para(
    doc: Document,
    text: str,
    bold: bool = False,
    italic: bool = False,
    size: int = 11,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
) -> None:
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic


def build_lesson_docx(
    output_path: str,
    subject: str,
    group_name: str,
    lesson_date: str,
    topic_num: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    teacher_name: str,
    plan: dict,
    mode: str = "full",
    images: Optional[List[dict]] = None,
) -> str:
    """Kattaqo'rg'on shahar 3-son texnikumi andozasi asosida .docx hujjat yaratadi."""
    doc = Document()

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(1.5)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Times New Roman"
    normal_style.font.size = Pt(11)

    # ── 1. TEPADAGI BLOK: CHAPDA (Fan/Guruh/Sana) + O'NGDA (A.Sadullayev) ──
    top_layout = doc.add_table(rows=1, cols=2)
    top_layout.alignment = WD_TABLE_ALIGNMENT.CENTER
    _remove_table_borders(top_layout)
    left_cell = top_layout.cell(0, 0)
    right_cell = top_layout.cell(0, 1)
    left_cell.width = Cm(8.5)
    right_cell.width = Cm(9.0)

    left_cell.text = ""
    meta_tbl = left_cell.add_table(rows=3, cols=2)
    _set_table_borders(meta_tbl)
    for r_idx, (k, v) in enumerate([("Fan", subject), ("Guruh", group_name), ("Sana", lesson_date)]):
        meta_tbl.cell(r_idx, 0).width = Cm(2.5)
        meta_tbl.cell(r_idx, 1).width = Cm(5.5)
        _write_cell(meta_tbl.cell(r_idx, 0), k, bold=True, size=10, fill="F2F4F7")
        _write_cell(meta_tbl.cell(r_idx, 1), v, size=10)

    right_cell.text = ""
    for idx, (line, is_bold) in enumerate(FIXED_APPROVAL_LINES):
        p = right_cell.paragraphs[0] if idx == 0 else right_cell.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(line)
        run.font.name = "Times New Roman"
        run.font.size = Pt(10.5)
        run.bold = is_bold

    # ── 2. SARLAVHA VA MAVZU ──
    _add_heading(
        doc,
        "O‘QUV MASHG‘ULOTINING O‘QITISH TEXNOLOGIYASI",
        size=12,
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )

    topic_tbl = doc.add_table(rows=1, cols=2)
    topic_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(topic_tbl)
    topic_tbl.cell(0, 0).width = Cm(3.2)
    topic_tbl.cell(0, 1).width = Cm(14.3)
    num_label = f"{topic_num}-mavzu" if topic_num else "Mavzu"
    _write_cell(topic_tbl.cell(0, 0), num_label, bold=True, size=10.5, fill="F2F4F7")
    _write_cell(topic_tbl.cell(0, 1), topic_title, bold=True, size=10.5)

    # ── 3. TEXNOLOGIK MODEL ──
    _add_heading(doc, "1. O‘quv mashg‘ulotining o‘qitish texnologik modeli", size=11)

    model_tbl = doc.add_table(rows=12, cols=3)
    model_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(model_tbl)

    col_widths = (Cm(5.0), Cm(4.2), Cm(8.3))
    for row in model_tbl.rows:
        for c_i, w in enumerate(col_widths):
            row.cells[c_i].width = w

    def merge_right(r_idx: int, left_text: str, right_text: str, left_bold: bool = True, fill_left: Optional[str] = "F7F9FC"):
        c0 = model_tbl.cell(r_idx, 0)
        c_merged = model_tbl.cell(r_idx, 1).merge(model_tbl.cell(r_idx, 2))
        _write_cell(c0, left_text, bold=left_bold, size=10, fill=fill_left)
        _write_cell(c_merged, right_text, size=10)

    merge_right(0, f"Vaqt: {duration}", f"Talabalar soni: {students_count}", left_bold=True, fill_left="F2F4F7")
    merge_right(1, "Fan", subject)
    merge_right(2, "O‘quv mashg‘ulotining shakli va turi", plan.get("shakli_va_turi") or lesson_type)

    reja_items = plan.get("reja") or []
    reja_text = "O‘quv mashg‘ulotining rejasi:\n" + "\n".join(
        f"{i}. {item}" for i, item in enumerate(reja_items, 1)
    )
    reja_cell = model_tbl.cell(3, 0).merge(model_tbl.cell(3, 2))
    _write_cell(reja_cell, reja_text, bold=False, size=10)

    merge_right(4, "Mashg‘ulotning maqsadi", plan.get("maqsadi", ""))

    pv_hdr = model_tbl.cell(5, 0).merge(model_tbl.cell(5, 1))
    on_hdr = model_tbl.cell(5, 2)
    _write_cell(pv_hdr, "Pedagogik vazifalar", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E9EEF5")
    _write_cell(on_hdr, "O‘quv faoliyati natijalari", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E9EEF5")

    pv_body = model_tbl.cell(6, 0).merge(model_tbl.cell(6, 1))
    on_body = model_tbl.cell(6, 2)
    pv_text = "\n".join(f"• {x}" for x in (plan.get("pedagogik_vazifalar") or []))
    on_text = "\n".join(f"• {x}" for x in (plan.get("oquv_faoliyati_natijalari") or []))
    _write_cell(pv_body, pv_text, size=9.5)
    _write_cell(on_body, on_text, size=9.5)

    merge_right(7, "O‘qitish metodlari", plan.get("oqitish_metodlari", ""))
    merge_right(8, "O‘quv faoliyatini tashkil etish shakli", plan.get("tashkil_etish_shakli", ""))
    merge_right(9, "O‘qitish vositalari", plan.get("oqitish_vositalari", ""))
    merge_right(10, "O‘qitish shart-sharoiti", plan.get("shart_sharoiti", ""))
    merge_right(11, "Qaytar aloqaning usul va vositalari", plan.get("qaytar_aloqa", ""))

    # ── 4. TEXNOLOGIK XARITA ──
    _add_heading(doc, "O‘quv mashg‘ulotining texnologik xaritasi", size=11)

    map_tbl = doc.add_table(rows=5, cols=3)
    map_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(map_tbl)
    map_widths = (Cm(3.7), Cm(7.3), Cm(6.5))
    for row in map_tbl.rows:
        for c_i, w in enumerate(map_widths):
            row.cells[c_i].width = w

    stage_hdr = map_tbl.cell(0, 0).merge(map_tbl.cell(1, 0))
    content_hdr = map_tbl.cell(0, 1).merge(map_tbl.cell(0, 2))
    _write_cell(stage_hdr, "Ish bosqichlari va vaqti", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E9EEF5")
    _write_cell(content_hdr, "Faoliyat mazmuni", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E9EEF5")
    _write_cell(map_tbl.cell(1, 1), "O‘qituvchi", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="F2F4F7")
    _write_cell(map_tbl.cell(1, 2), "O‘quvchi", bold=True, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, fill="F2F4F7")

    _write_cell(
        map_tbl.cell(2, 0),
        f"1-bosqich.\nO‘quv mashg‘ulotiga kirish\n({plan.get('xarita_kirish_vaqt', '5 daq.')})",
        bold=True,
        size=9.5,
        fill="F7F9FC",
    )
    _write_cell(map_tbl.cell(2, 1), plan.get("xarita_kirish_oqituvchi", ""), size=9.5)
    _write_cell(map_tbl.cell(2, 2), plan.get("xarita_kirish_oquvchi", ""), size=9.5)

    asosiy_oqt = "\n\n".join(plan.get("xarita_asosiy_oqituvchi") or [])
    asosiy_oqv = "\n\n".join(plan.get("xarita_asosiy_oquvchi") or [])
    _write_cell(
        map_tbl.cell(3, 0),
        f"2-bosqich.\nAsosiy qism\n({plan.get('xarita_asosiy_vaqt', '65 daq.')})",
        bold=True,
        size=9.5,
        fill="F7F9FC",
    )
    _write_cell(map_tbl.cell(3, 1), asosiy_oqt, size=9.5)
    _write_cell(map_tbl.cell(3, 2), asosiy_oqv, size=9.5)

    _write_cell(
        map_tbl.cell(4, 0),
        f"4-bosqich.\nYakuniy bosqich\n({plan.get('xarita_yakuniy_vaqt', '10 daq.')})",
        bold=True,
        size=9.5,
        fill="F7F9FC",
    )
    _write_cell(map_tbl.cell(4, 1), plan.get("xarita_yakuniy_oqituvchi", ""), size=9.5)
    _write_cell(map_tbl.cell(4, 2), plan.get("xarita_yakuniy_oquvchi", ""), size=9.5)

    # ── 5. O'QITUVCHI IMZO QATORI ──
    doc.add_paragraph().paragraph_format.space_after = Pt(4)
    sig_tbl = doc.add_table(rows=1, cols=2)
    sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _remove_table_borders(sig_tbl)
    sig_tbl.cell(0, 0).width = Cm(8.5)
    sig_tbl.cell(0, 1).width = Cm(9.0)
    _write_cell(sig_tbl.cell(0, 0), "Fan o‘qituvchisi:", bold=True, size=11)
    _write_cell(sig_tbl.cell(0, 1), teacher_name, bold=True, size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)

    # ── 6. FULL / PRO REJIM BO'LSA: 1–5-ILOVALAR ──
    if mode in ("full", "pro"):
        doc.add_page_break()
        _append_ilova_1(doc, plan, images or [])
        if mode == "pro":
            doc.add_page_break()
        _append_ilova_2(doc, plan, is_pro=(mode == "pro"))
        if mode == "pro":
            doc.add_page_break()
        _append_ilova_3(doc, plan)
        _append_ilova_4(doc, plan)
        if mode == "pro":
            doc.add_page_break()
        _append_ilova_5(doc, plan, images or [])

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    doc.save(output_path)
    return output_path


def _append_ilova_1(doc: Document, plan: dict, images: List[dict]) -> None:
    _add_heading(doc, "1-ilova", size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _add_heading(
        doc,
        plan.get("ilova1_sarlavha", "MASHG‘ULOT MATERIALLARI").upper(),
        size=12,
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )

    sections = plan.get("ilova1_bolimlar") or []
    img_idx = 0

    for s_idx, sec in enumerate(sections):
        _add_heading(doc, sec.get("sarlavha", ""), size=11)
        for para in (sec.get("matn") or "").split("\n"):
            if para.strip():
                _add_body_para(doc, para.strip(), size=11)

        if img_idx < len(images):
            _insert_image(doc, images[img_idx], img_idx + 1)
            img_idx += 1

        if s_idx == 1 and plan.get("ilova1_jadval1_qatorlar"):
            _add_dynamic_table(
                doc,
                plan.get("ilova1_jadval1_ustunlar") or ["Bosqich", "Amal", "Natija"],
                [
                    [r.get("ustun1", ""), r.get("ustun2", ""), r.get("ustun3", "")]
                    for r in plan["ilova1_jadval1_qatorlar"]
                ],
            )
        elif s_idx == 2 and plan.get("ilova1_jadval2_qatorlar"):
            _add_dynamic_table(
                doc,
                plan.get("ilova1_jadval2_ustunlar") or ["Vaziyat", "To‘g‘ri yechim"],
                [
                    [r.get("ustun1", ""), r.get("ustun2", "")]
                    for r in plan["ilova1_jadval2_qatorlar"]
                ],
            )
        elif s_idx == 3 and plan.get("ilova1_jadval3_qatorlar"):
            _add_dynamic_table(
                doc,
                plan.get("ilova1_jadval3_ustunlar") or ["Nazorat mezoni", "Harakat", "Kuzatuv belgisi"],
                [
                    [r.get("ustun1", ""), r.get("ustun2", ""), r.get("ustun3", "")]
                    for r in plan["ilova1_jadval3_qatorlar"]
                ],
            )

    while img_idx < len(images):
        _insert_image(doc, images[img_idx], img_idx + 1)
        img_idx += 1

    if plan.get("ilova1_xulosa"):
        _add_heading(doc, "Xulosa", size=11)
        _add_body_para(doc, plan["ilova1_xulosa"], size=11)


def _insert_image(doc: Document, img_item: dict, num: int) -> None:
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(4)
    p_img.paragraph_format.space_after = Pt(2)
    run = p_img.add_run()
    run.add_picture(io.BytesIO(img_item["bytes"]), width=Cm(13.0))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_after = Pt(6)
    cap_run = p_cap.add_run(f"{num}-rasm. {img_item['caption']}")
    cap_run.font.name = "Times New Roman"
    cap_run.font.size = Pt(9.5)
    cap_run.italic = True
    cap_run.font.color.rgb = RGBColor(80, 80, 80)


def _add_dynamic_table(doc: Document, headers: List[str], rows: List[List[str]]) -> None:
    if not headers or not rows:
        return
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(tbl)

    for c_i, h in enumerate(headers):
        _write_cell(tbl.cell(0, c_i), h, bold=True, size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER, fill="E9EEF5")
    for r_i, row in enumerate(rows, 1):
        for c_i, val in enumerate(row):
            _write_cell(tbl.cell(r_i, c_i), val, size=9.5)

    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def _append_ilova_2(doc: Document, plan: dict, is_pro: bool = False) -> None:
    _add_heading(doc, "2-ilova", size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _add_heading(doc, "MUSTAHKAMLASH UCHUN SAVOLLAR", size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
    rows = [
        [str(i), qa.get("savol", ""), qa.get("javob", "")]
        for i, qa in enumerate(plan.get("ilova2_savollar") or [], 1)
    ]
    _add_dynamic_table(doc, ["№", "Savol", "Javob (o‘qituvchi uchun)"], rows)

    testlar = plan.get("ilova2_testlar") or []
    if is_pro and testlar:
        _add_heading(doc, "NAZORAT TEST SAVOLLARI", size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
        keys = []
        for idx, t in enumerate(testlar, 1):
            _add_body_para(doc, f"{idx}. {t.get('savol', '')}", bold=True, size=10.5, align=WD_ALIGN_PARAGRAPH.LEFT)
            _add_body_para(
                doc,
                f"A) {t.get('a', '')}    B) {t.get('b', '')}\nC) {t.get('c', '')}    D) {t.get('d', '')}",
                size=10,
                align=WD_ALIGN_PARAGRAPH.LEFT,
            )
            keys.append(f"{idx}-{t.get('togri', '')}")
        _add_body_para(doc, "Test javoblari kaliti: " + ", ".join(keys), bold=True, italic=True, size=10)


def _append_ilova_3(doc: Document, plan: dict) -> None:
    _add_heading(doc, "3-ilova", size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _add_heading(doc, "KICHIK GURUHDA ISHLASH QOIDASI", size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
    for rule in plan.get("ilova3_qoidalar") or []:
        _add_body_para(doc, f"• {rule}", size=10.5)

    _add_heading(doc, "Guruh topshiriqlari:", size=11)
    rows = [
        [g.get("guruh_nomi", ""), g.get("topshiriq", "")]
        for g in (plan.get("ilova3_guruhlar") or [])
    ]
    _add_dynamic_table(doc, ["Guruh", "Amaliy topshiriq"], rows)


def _append_ilova_4(doc: Document, plan: dict) -> None:
    _add_heading(doc, "4-ilova", size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _add_heading(doc, "GURUH ISHINI BAHOLASH MEZONI", size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
    mezonlar = plan.get("ilova4_mezonlar") or []
    total = sum(int(m.get("ball", 5)) for m in mezonlar)
    rows = [[m.get("mezon", ""), str(m.get("ball", 5))] for m in mezonlar]
    rows.append(["Jami", str(total)])
    _add_dynamic_table(doc, ["Mezon", "Maksimal ball"], rows)
    _add_body_para(
        doc,
        "Baho: 18–20 ball — “5” (a’lo); 15–17 ball — “4” (yaxshi); 12–14 ball — “3” (qoniqarli); 12 balldan kam — “2” (qoniqarsiz).",
        size=10.5,
        italic=True,
    )

    cheklist = plan.get("ilova4_cheklist") or []
    if cheklist:
        _add_heading(doc, "AMALIY MASHG‘ULOT KUZATUV CHEK-LISTI", size=11)
        chk_rows = [[str(i), c, "[  ] Ha   [  ] Yo‘q"] for i, c in enumerate(cheklist, 1)]
        _add_dynamic_table(doc, ["№", "Kuzatuv ko‘rsatkichi", "Bajarilishi"], chk_rows)


def _append_ilova_5(doc: Document, plan: dict, images: List[dict]) -> None:
    _add_heading(doc, "5-ilova", size=11, align=WD_ALIGN_PARAGRAPH.RIGHT)
    _add_heading(doc, "UYGA VAZIFA", size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
    for i, task in enumerate(plan.get("ilova5_uyga_vazifa") or [], 1):
        _add_body_para(doc, f"{i}. {task}", size=10.5)

    glossariy = plan.get("ilova5_glossariy") or []
    if glossariy:
        _add_heading(doc, "TAYANCH TUSHUNCHALAR LUG‘ATI (GLOSSARIY)", size=11)
        _add_dynamic_table(
            doc,
            ["Atama", "Ta’rifi"],
            [[g.get("atama", ""), g.get("tarif", "")] for g in glossariy],
        )

    sources = list(plan.get("manbalar") or [])
    for img in images:
        sources.append(img["credit"])
    if sources:
        _add_body_para(doc, "Manbalar: " + "; ".join(sources) + ".", size=9.5, italic=True)
