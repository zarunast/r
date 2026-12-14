"""Печатная форма проекта приказа о зачислении в вуз."""
from collections import defaultdict
from copy import deepcopy
from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

PROGRAMS = {
    "бак": "бакалавриата", "бакалавр": "бакалавриата", "бакалавриат": "бакалавриата",
    "спец": "специалитета", "специалист": "специалитета", "специалитет": "специалитета",
    "маг": "магистратуры", "магистр": "магистратуры", "магистратура": "магистратуры",
    "асп": "аспирантуры", "аспирант": "аспирантуры", "аспирантура": "аспирантуры",
}

FINANCING = {
    "general": "на бюджетные места по основному конкурсу",
    "special": "на бюджетные места в пределах особой квоты",
    "separate": "на бюджетные места в пределах отдельной квоты",
    "target": "на бюджетные места в пределах целевой квоты",
    "paid": "на места по договорам об оказании платных образовательных услуг",
}


def enrollment_document(group, entries, order_number, order_date, enrolled_at):
    sections = {(group.campaign, group.study_form, group.quota.value): {group.direction: entries}}
    return render_order(sections, order_number, order_date, enrolled_at, group.protocol_number, group.protocol_date)


def consolidated_document(entries, order):
    sections = defaultdict(lambda: defaultdict(list))
    for app, person in entries:
        sections[(app.campaign, app.study_form, app.quota)][app.direction].append((app, person))
    return render_order(sections, order.order_number, order.order_date, order.enrolled_at,
                        order.protocol_number, order.protocol_date)


def render_order(sections, order_number, order_date, enrolled_at, protocol_number, protocol_date):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin, section.right_margin = Cm(2.5), Cm(1.7)
    section.top_margin, section.bottom_margin = Cm(1.7), Cm(1.7)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.05
    numbering = section.header.paragraphs[0]
    numbering.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    numbering._p.append(field)
    section.different_first_page_header_footer = True

    def centered(text, *, bold=False):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next = True
        paragraph.add_run(text).bold = bold
        return paragraph

    def body(text):
        paragraph = doc.add_paragraph(text)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        paragraph.paragraph_format.first_line_indent = Cm(1)
        return paragraph

    def signatures():
        for text in ("Ректор", "Проект подготовил\nОтветственный секретарь приёмной комиссии"):
            paragraph = doc.add_paragraph(text)
            paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(8))
            paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(13))
            paragraph.add_run("\t________________\t________________")
            paragraph.paragraph_format.keep_together = True

    authority = centered(
        "МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ\n"
        "ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ БЮДЖЕТНОЕ ОБРАЗОВАТЕЛЬНОЕ\n"
        "УЧРЕЖДЕНИЕ ВЫСШЕГО ОБРАЗОВАНИЯ\n"
        "«БРЯНСКИЙ ГОСУДАРСТВЕННЫЙ ТЕХНИЧЕСКИЙ УНИВЕРСИТЕТ»\n(БГТУ)"
    )
    authority.runs[0].font.size = Pt(10)
    title = centered("ПРОЕКТ ПРИКАЗА", bold=True)
    title.paragraph_format.space_before = Pt(12)
    title.runs[0].font.size = Pt(14)
    metadata = doc.add_paragraph(f"{order_date:%d.%m.%Y}\tг. Брянск\t№ {order_number}")
    metadata.paragraph_format.tab_stops.add_tab_stop(Cm(8.4), WD_TAB_ALIGNMENT.CENTER)
    metadata.paragraph_format.tab_stops.add_tab_stop(Cm(16.8), WD_TAB_ALIGNMENT.RIGHT)
    metadata.paragraph_format.keep_with_next = True
    subject = doc.add_paragraph("О зачислении на первый курс")
    subject.paragraph_format.space_after = Pt(16)
    subject.paragraph_format.keep_with_next = True

    protocol_date_text = f"{protocol_date:%d.%m.%Y}" if protocol_date else "__________"
    body(f"На основании решения приёмной комиссии от {protocol_date_text} г. "
         f"(протокол № {protocol_number or '____'})")
    doc.add_paragraph().add_run("ПРИКАЗЫВАЮ:").bold = True
    for index, (campaign, study_form, quota) in enumerate(sections, 1):
        form = study_form.lower()
        form = {"очная": "очной", "очно-заочная": "очно-заочной", "заочная": "заочной"}.get(form, form)
        level = PROGRAMS.get(campaign.strip().lower(), "высшего образования")
        body(f"{index}. Зачислить с {enrolled_at:%d.%m.%Y} г. на первый курс {form} формы обучения "
             f"{FINANCING[quota]} на образовательные программы {level} поступающих, "
             f"указанных в приложении {index} к настоящему приказу.")
    body(f"{len(sections) + 1}. Управлению делопроизводством довести приказ до сведения структурных подразделений университета.")
    signatures()

    for index, directions in enumerate(sections.values(), 1):
        heading = doc.add_paragraph(
            f"продолжение приказа\n№ {order_number} от {order_date:%d.%m.%Y}\n\nПриложение {index}"
        )
        heading.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        heading.paragraph_format.page_break_before = True
        heading.paragraph_format.keep_with_next = True
        for direction, entries in directions.items():
            centered(direction, bold=True)
            add_table(doc, entries)
        doc.add_paragraph(f"Итого по приложению: {sum(map(len, directions.values()))}")
        signatures()
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def add_table(doc, entries):
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = (Cm(1.4), Cm(4.5), Cm(4.8))
    for column, width in zip(table.columns, widths):
        column.width = width
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    has_snils = all(person.profile.get("СНИЛС") for _, person in entries)
    headers = ("№\nп/п", "СНИЛС" if has_snils else "СНИЛС / номер ЕПГУ", "Конкурсные\nбаллы")
    rows = [headers, *(
        (f"{number}.", str(person.profile.get("СНИЛС") or person.number),
         str(app.total_score))
        for number, (app, person) in enumerate(entries, 1)
    )]
    header, *members = rows

    def fill(row, values, *, is_header=False):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = width
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_after = Pt(1)
            paragraph.paragraph_format.keep_with_next = is_header
            paragraph.add_run(value).bold = is_header

    fill(table.rows[0], header, is_header=True)
    if members:
        prototype = table.add_row()
        fill(prototype, members[0])
        for member in members[1:]:
            element = deepcopy(prototype._tr)
            for label, value in zip(element.xpath(".//w:t"), member):
                label.text = value
            table._tbl.append(element)
