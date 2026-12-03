"""Проект приказа по зарегистрированным зачислениям СПО."""
from collections import defaultdict
from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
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
    section.left_margin = section.right_margin = Cm(2.2)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    numbering = section.footer.paragraphs[0]
    numbering.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    numbering._p.append(field)
    for title in (
        "МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ",
        "ФГБОУ ВО «БРЯНСКИЙ ГОСУДАРСТВЕННЫЙ ТЕХНИЧЕСКИЙ УНИВЕРСИТЕТ»",
        "ПРОЕКТ ПРИКАЗА",
    ):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run(title).bold = True
    paragraph = doc.add_paragraph(f"{order_date:%d.%m.%Y}                         г. Брянск                         № {order_number}")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph("О зачислении на первый курс на образовательные программы среднего профессионального образования")
    doc.add_paragraph(f"На основании решения приёмной комиссии от {protocol_date:%d.%m.%Y} (протокол № {protocol_number})")
    doc.add_paragraph().add_run("ПРИКАЗЫВАЮ:").bold = True
    for index, (quota, form, effective) in enumerate(groups, 1):
        count = len(sections[(quota, form, effective)])
        doc.add_paragraph(f"{index}. Зачислить с {effective:%d.%m.%Y} на первый курс ({form.lower()} форма обучения) "
                          f"на {QUOTAS[quota]} согласно приложению {index}. Количество зачисленных: {count}.")
    doc.add_paragraph("Ректор ____________________")
    doc.add_paragraph("Проект подготовил ____________________")

    for index, group in enumerate(groups, 1):
        doc.add_page_break()
        heading = doc.add_paragraph(f"Приложение {index}\nк проекту приказа № {order_number} от {order_date:%d.%m.%Y}")
        heading.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        title = doc.add_paragraph("ПОЛИТЕХНИЧЕСКИЙ КОЛЛЕДЖ")
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title.runs[0].bold = True
        programs = defaultdict(list)
        for app, person in sections[group]:
            programs[app.direction].append((app, person))
        for program, entries in programs.items():
            caption = doc.add_paragraph(program)
            caption.paragraph_format.keep_with_next = True
            caption.runs[0].bold = True
            table = doc.add_table(rows=1, cols=3)
            table.style = "Table Grid"
            table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            for cell, label in zip(table.rows[0].cells, ("№ п/п", "СНИЛС / номер ЕПГУ", "Средний балл аттестата")):
                cell.text = label
                cell.paragraphs[0].runs[0].bold = True
            for number_in_program, (app, person) in enumerate(entries, 1):
                values = (str(number_in_program), str(person.profile.get("СНИЛС") or f"ЕПГУ {person.number}"),
                          f"{display_score(app):.2f}".replace(".", ","))
                for cell, value in zip(table.add_row().cells, values):
                    cell.text = value
            doc.add_paragraph(f"Итого по программе: {len(entries)}")
        doc.add_paragraph(f"Итого по приложению: {len(sections[group])}")
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
