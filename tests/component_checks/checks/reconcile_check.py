# -*- coding: utf-8 -*-
"""Проверка 5: сквозная интеграция — полный прогон всех чекеров."""
import json

from checks import kit_check, material_check, revision_check, field_check

REQUIRED_STATUSES = {"OK", "РАСХОЖДЕНИЕ", "НЕЧИТАЕМО", "НЕТ В КОМПЛЕКТЕ", "ПРОПУЩЕНО", "НЕТ В ТЗ"}


def run(kit_dir: str):
    results = [
        kit_check.run(kit_dir),
        material_check.run(kit_dir),
        revision_check.run(kit_dir),
        field_check.run(kit_dir),
    ]
    all_statuses = {i["status"] for r in results for i in r["issues"]}
    covered = REQUIRED_STATUSES & all_statuses

    report = {
        "part": "полный комплект",
        "results": results,
        "coverage": sorted(covered),
    }
    try:
        json.dumps(report, ensure_ascii=False, indent=2)
        json_ok = True
    except TypeError:
        json_ok = False

    passed = json_ok and len(covered) >= 5
    return {
        "check": "Сквозная интеграция",
        "passed": passed,
        "issues": [{
            "severity": "info" if passed else "high",
            "status": "OK" if passed else "ОШИБКА",
            "message": f"Покрытие статусами сверки: {len(covered)} из {len(REQUIRED_STATUSES)}; JSON собирается: {json_ok}",
        }],
    }
