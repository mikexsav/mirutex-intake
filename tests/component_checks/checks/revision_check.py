# -*- coding: utf-8 -*-
"""Проверка 3: конфликт исполнения (Вал 1 ≠ Вал 1-01)."""
import re

from checks.core import STATUS_OK, STATUS_MISMATCH
from fixtures.demo_data import TZ_PARTS, DRAWINGS


def extract_revision(part_name: str) -> str:
    """Вал 1 -> 00, Вал 1-01 -> 01, Вал 1-12 -> 12."""
    m = re.search(r"-(\d{1,2})\s*$", part_name)
    return f"{int(m.group(1)):02d}" if m else "00"


def match(drawing_part: str, tz_part: str) -> bool:
    return extract_revision(drawing_part) == extract_revision(tz_part)


def run(kit_dir: str = None):
    issues = []
    for part, tz in TZ_PARTS.items():
        dr = DRAWINGS.get(part)
        if dr is None:
            continue
        required = tz.get("revision", "00")
        on_drawing = dr["revision"]
        if required == on_drawing:
            issues.append({
                "severity": "info",
                "status": STATUS_OK,
                "message": f"{part}: исполнение {on_drawing} соответствует требуемому {required}",
            })
        else:
            issues.append({
                "severity": "high",
                "status": STATUS_MISMATCH,
                "message": f"{part}: ТЗ требует исп. {required}, на чертеже исп. {on_drawing}",
            })
    return {"check": "Конфликт исполнения", "passed": True, "issues": issues}
