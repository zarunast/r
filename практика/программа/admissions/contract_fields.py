"""Поля договора и допсоглашения СПО на общем бланке БГТУ."""
from pathlib import Path

from .importer import text
from .models import Applicant, Application
from .services import render_contract

TEMPLATE = Path(__file__).with_name("templates") / "college-contract.docx"
FIELDS = (
    "contract_date",
    "addendum_date",
    "customer_name",
    "customer_representative",
    "customer_authority",
    "customer_birth",
    "customer_address",
    "customer_passport",
    "customer_bank",
    "customer_phone",
    "full_name",
    "student_birth",
    "student_address",
    "student_passport",
    "student_bank",
    "student_email",
    "student_phone",
    "faculty",
    "program_title",
    "program_direction",
    "study_duration",
    "individual_duration",
    "qualification_document",
    "student_category",
    "total_cost",
    "year_cost",
    "semester_cost",
    "payment_first",
    "payment_first_date",
    "payment_second",
    "payment_second_date",
    "academic_year",
    "first_academic_year",
    "contract_copies",
    "addendum_copies",
)
BLANK = "____________________"


def draft_document(session, contract):
    app = session.get(Application, contract.application_id)
    person = session.get(Applicant, app.applicant_number)
    profile = {key: text(value) for data in (app.source, person.profile)
               for key, value in data.items() if text(value)}
    issued = contract.created_at.strftime("%d.%m.%Y")
    academic_year = f"{app.year}–{app.year + 1}"
    values = {
        "contract_date": issued,
        "addendum_date": issued,
        "student_birth": profile.get("Дата рождения"),
        "student_address": profile.get("Адрес"),
        "student_phone": profile.get("Телефон"),
        "student_email": profile.get("Почта") or profile.get("Электронная почта"),
        "student_passport": profile.get("Паспорт") or ", ".join(filter(None, (
            " ".join(filter(None, (profile.get("Серия"), profile.get("Номер")))),
            profile.get("Кем выдан"), profile.get("Дата выдачи"),
        ))),
        "full_name": " ".join(filter(None, (person.surname, person.first_name, person.patronymic))),
        "program_title": profile.get("Обр.программа") or app.direction,
        "program_direction": f"{app.study_form} · {app.direction}",
        "faculty": "Политехнический колледж БГТУ",
        "first_academic_year": academic_year,
        "academic_year": academic_year,
        "contract_copies": "2",
        "addendum_copies": "2",
    }
    return render_contract(session, contract, TEMPLATE, {
        key: values.get(key) or BLANK for key in FIELDS
    })
