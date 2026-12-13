# -*- coding: utf-8 -*-
"""Проверка 2: конфликт материала между чертежом и ТЗ."""
from checks.core import (STATUS_OK, STATUS_MISMATCH, STATUS_UNREADABLE,
                         is_readable)
from fixtures.demo_data import TZ_PARTS, DRAWINGS


def normalize_material(s):
    return (s or "").lower().replace("сталь", "").replace(" ", "").replace("-", "")


def run(kit_dir: str = None):
    issues = []
    for part, tz in TZ_PARTS.items():
        dr = DRAWINGS.get(part)
        if dr is None:
            continue  # нет чертежа — это ловит kit_check
        conf = dr["material_confidence"]
        if not is_readable(conf):
            issues.append({
                "severity": "high",
                "status": STATUS_UNREADABLE,
                "message": f"{part}: материал нечитаем (уверенность {conf:.2f} < порога), ТЗ: «{tz['material']}», {tz['tz_point']}",
            })
        elif normalize_material(dr["material"]) == normalize_material(tz["material"]):
            issues.append({
                "severity": "info",
                "status": STATUS_OK,
                "message": f"{part}: материал «{dr['material']}» совпадает с ТЗ ({tz['tz_point']})",
            })
        else:
            issues.append({
                "severity": "high",
                "status": STATUS_MISMATCH,
                "message": f"{part}: чертёж «{dr['material']}» против ТЗ «{tz['material']}» ({tz['tz_point']})",
            })
    return {"check": "Конфликт материала", "passed": True, "issues": issues}
