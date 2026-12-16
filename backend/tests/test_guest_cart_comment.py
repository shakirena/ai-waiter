"""Нормализация комментария строки корзины (#93, ADR-10.5; spec FR-6, E-13; ТЗ AI-3).

Нормализованный комментарий — ключ слияния строк ``UNIQUE (tenant_id, visit_id, menu_item_id, comment)``:
NFC, без управляющих (Cc) и форматирующих, в том числе bidi (Cf), символов, пробелы схлопнуты, края
обрезаны; регистр не меняется (решение владельца, Q-4).
"""

from __future__ import annotations

import unicodedata

import pytest

from app.guest.cart import normalize_comment


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("без лука", "без лука"),
        ("  без   лука ", "без лука"),
        ("без\tлука\nпожалуйста", "без лука пожалуйста"),
        ("без\r\n\r\nлука", "без лука"),
        ("   \t\n ", ""),
        (" без лука　", "без лука"),  # неразрывный, em- и идеографический пробелы
        ("без лука ", "без лука"),  # разделители строк и абзацев
        ("bez\x00so\x07ğan\x7f\x85", "bezsoğan"),  # C0, DEL, C1 — управляющие
        ("‮кул‬", "кул"),  # bidi override
        ("a⁦b⁩c‏d‎", "abcd"),  # bidi isolate и метки направления
        ("zero​width‍﻿", "zerowidth"),  # zero-width и BOM
        ("Без лука", "Без лука"),  # регистр значим (Q-4)
        ("acaí", "acaí"),  # NFC: e + combining acute → один символ
    ],
)
def test_normalize_comment(raw: str, expected: str) -> None:
    assert normalize_comment(raw) == expected


def test_result_is_nfc_after_removing_format_chars() -> None:
    """Символ форматирования между буквой и комбинирующим знаком: после удаления пара составляется."""
    result = normalize_comment("e‍́")
    assert result == "é"
    assert unicodedata.is_normalized("NFC", result)


def test_case_is_preserved_so_lines_differ() -> None:
    assert normalize_comment("Без лука") != normalize_comment("без лука")


def test_idempotent() -> None:
    raw = " ‮ Острый\t\tсоус ​ "
    once = normalize_comment(raw)
    assert normalize_comment(once) == once == "Острый соус"


def test_no_control_or_format_chars_survive() -> None:
    raw = "".join(chr(code) for code in range(0x0000, 0x0300)) + "​‎‪⁦﻿"
    result = normalize_comment(raw)
    assert all(unicodedata.category(ch) not in {"Cc", "Cf"} for ch in result)
    assert "  " not in result and result == result.strip()
