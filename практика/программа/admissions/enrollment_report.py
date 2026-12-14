"""Проект приказа по зарегистрированным зачислениям СПО."""
from collections import defaultdict
from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from sqlalchemy import select

from .college import display_score
from .models import Applicant, Application

ORDER_NUMBER = Application.source["enrollment_order"].as_string()
QUOTAS = {
    "special": "места в пределах особой квоты",
    "separate": "места в пределах отдельной квоты",
    "target": "места в пределах целевой квоты",
    "general": "бюджетные места по основному конкурсу",
    "paid": "места по договорам об оказании платных образовательных услуг",
}


def study_form_genitive(form):
    return {"очная": "очной", "очно-заочная": "очно-заочной",
            "заочная": "заочной"}.get(form.lower(), form.lower())

def enrolled_for_report(year):
    return select(Application).where(
        Application.year == year, Application.campaign == "СПО",
        Application.status == "enrolled", Application.enrolled_at.is_not(None),
        ORDER_NUMBER.is_not(None), ORDER_NUMBER != "",
    )


def registered_order_numbers(session, year):
    scope = enrolled_for_report(year).subquery()
    number = scope.c.source["enrollment_order"].as_string()
    return sorted(session.scalars(select(number).distinct()).all())


def enrollment_document(session, year, order_number, order_date, protocol_number, protocol_date,
                        all_enrolled=False):
    query = select(Application, Applicant).join(Applicant).where(
        Application.year == year, Application.campaign == "СПО",
        Application.status == "enrolled", Application.enrolled_at.is_not(None),
    ) if all_enrolled else enrolled_for_report(year).add_columns(Applicant).join(Applicant).where(
        ORDER_NUMBER == order_number)
    rows = session.execute(query.order_by(Application.direction, Application.total_score.desc(),
                                          Application.applicant_number)).all()
    if not rows:
        raise LookupError("В выбранном списке нет зачисленных абитуриентов")
    sections = defaultdict(list)
    for app, person in rows:
        sections[(app.quota, app.study_form, app.enrolled_at.date())].append((app, person))
    groups = sorted(sections, key=lambda group: (list(QUOTAS).index(group[0]), group[1], group[2]))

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
        for text in ("Ректор", "Проект подготовил\nДиректор ПК БГТУ"):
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
    forms = {form for _, form, _ in groups}
    form_text = f"{study_form_genitive(next(iter(forms)))} формы обучения " if len(forms) == 1 else ""
    subject = doc.add_paragraph(f"О зачислении на первый курс\n{form_text}на образовательные\n"
                                "программы среднего профессионального образования")
    subject.paragraph_format.space_after = Pt(16)
    subject.paragraph_format.keep_with_next = True
    body(f"На основании решения приёмной комиссии от {protocol_date:%d.%m.%Y} г. "
         f"(протокол № {protocol_number})")
    doc.add_paragraph().add_run("ПРИКАЗЫВАЮ:").bold = True
    for index, (quota, form, effective) in enumerate(groups, 1):
        financing = (
            "на места по договорам об оказании платных образовательных услуг"
            if quota == "paid"
            else "на места в рамках контрольных цифр приёма за счёт бюджетных ассигнований федерального бюджета"
        )
        category = f", поступающих на {QUOTAS[quota]}" if quota not in {"general", "paid"} else ""
        body(f"{index}. На первый курс {study_form_genitive(form)} формы обучения {financing} зачислить "
             f"с {effective:%d.%m.%Y} г. поступающих, указанных в приложении {index} к настоящему приказу{category}, на образовательные программы среднего профессионального образования.")
    body(f"{len(groups) + 1}. Управлению делопроизводством довести приказ до сведения структурных подразделений университета.")
    signatures()

    for index, group in enumerate(groups, 1):
        heading = doc.add_paragraph(f"продолжение приказа\n№ {order_number} от {order_date:%d.%m.%Y}\n\nПриложение {index}")
        heading.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        heading.paragraph_format.page_break_before = True
        heading.paragraph_format.keep_with_next = True
        centered("ПОЛИТЕХНИЧЕСКИЙ КОЛЛЕДЖ", bold=True)
        programs = defaultdict(list)
        for app, person in sections[group]:
            programs[app.direction].append((app, person))
        for program, entries in programs.items():
            caption = centered(program, bold=True)
            caption.paragraph_format.space_before = Pt(7)
            table = doc.add_table(rows=1, cols=3)
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = False
            widths = (Cm(1.4), Cm(4.5), Cm(4.8))
            for column, width in zip(table.columns, widths):
                column.width = width
            table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            has_snils = all(person.profile.get("СНИЛС") for _, person in entries)
            headers = ("№\nп/п", "СНИЛС" if has_snils else "СНИЛС / номер ЕПГУ", "Средний балл\nаттестата")
            rows = [headers, *(
                (f"{number}.", str(person.profile.get("СНИЛС") or f"ЕПГУ {person.number}"),
                 f"{display_score(app):.4f}".replace(".", ","))
                for number, (app, person) in enumerate(entries, 1)
            )]
            for row_index, values in enumerate(rows):
                row = table.rows[0] if row_index == 0 else table.add_row()
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
                for cell, value, width in zip(row.cells, values, widths):
                    cell.width = width
                    paragraph = cell.paragraphs[0]
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    paragraph.paragraph_format.space_after = Pt(1)
                    paragraph.paragraph_format.keep_with_next = row_index == 0
                    paragraph.add_run(value).bold = row_index == 0
        doc.add_paragraph(f"Итого по приложению: {len(sections[group])}")
        signatures()
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
