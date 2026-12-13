# -*- coding: utf-8 -*-
"""Проверка 4: пропущенное и нечитаемое поле."""
from checks.core import (Field, STATUS_MISSING, STATUS_UNREADABLE,
                         STATUS_MISSING_TZ, is_readable)
from fixtures.demo_data import DRAWINGS, TZ_PARTS

# Требования к полям из ТЗ (парсер Word)
TZ_FIELDS = {
    "покрытие": {"value": None, "tz_point": None},
}


def run(kit_dir: str = None, part: str = "Вал 1"):
    issues = []
    dr = DRAWINGS.get(part, {})
    for fd in dr.get("fields", []):
        f = Field(**fd)
        tz_f = TZ_FIELDS.get(f.name)
        if f.value is None and (tz_f is None or tz_f["value"] is None):
            issues.append({
                "severity": "high",
                "status": STATUS_MISSING,
                "message": f"{part}, поле «{f.name}»: отсутствует и на чертеже, и в ТЗ — эскалация конструктору",
            })
        elif f.value is not None and not is_readable(f.confidence):
            issues.append({
                "severity": "high",
                "status": STATUS_UNREADABLE,
                "message": f"{part}, поле «{f.name}»: значение нечитаемо (уверенность {f.confidence:.2f} < 0.60)",
            })
        elif f.value is not None and tz_f is None:
            issues.append({
                "severity": "low",
                "status": STATUS_MISSING_TZ,
                "message": f"{part}, поле «{f.name}» = «{f.value}»: есть на чертеже, нет в ТЗ",
            })
    return {"check": f"Поля {part}", "passed": True, "issues": issues}
