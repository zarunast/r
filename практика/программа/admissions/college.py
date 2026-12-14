"""Правила учебного стенда СПО и представление конкурсного показателя."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

from sqlalchemy import case, func

CERTIFICATE_SCALE = 10_000


def is_college(campaign):
    return re.sub(r"[^а-я]", "", str(campaign).casefold()) in {
        "спо", "колледж", "среднеепрофессиональноеобразование",
    }


def campaign_name(campaign):
    return "СПО" if is_college(campaign) else campaign


def certificate_points(value):
    try:
        grade = Decimal(str(value).strip().replace(",", "."))
        if not grade.is_finite() or not Decimal(2) <= grade <= Decimal(5):
            raise ValueError
        return int((grade * CERTIFICATE_SCALE).to_integral_value(rounding=ROUND_HALF_UP))
    except (ValueError, InvalidOperation):
        raise ValueError("Средний балл документа об образовании должен быть от 2,0000 до 5,0000") from None


def score_expression(columns):
    return case((func.lower(columns.campaign) == "спо",
                 case((columns.source["Средний балл аттестата"].as_string().is_not(None),
                       columns.total_score / CERTIFICATE_SCALE))),
                else_=columns.total_score)


def display_score(application):
    return application.total_score / CERTIFICATE_SCALE if is_college(application.campaign) else application.total_score
