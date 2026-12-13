# -*- coding: utf-8 -*-
"""Проверка 1: полнота исходного комплекта."""
import os
import re

from fixtures.demo_data import TZ_PARTS

LEGACY_FORMATS = (".doc",)


def normalize(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\[\]()\[\].,_\-]", " ", s)
    return re.sub(r"\s+", "", s)


def find_file(part_name: str, kit_dir: str):
    files = os.listdir(kit_dir)
    target = normalize(part_name)
    for fn in files:
        stem = os.path.splitext(fn)[0]
        if target in normalize(stem):
            return fn
    return None


def run(kit_dir: str):
    issues = []
    for part in TZ_PARTS:
        fn = find_file(part, kit_dir)
        if fn is None:
            issues.append({
                "severity": "high",
                "status": "НЕТ В КОМПЛЕКТЕ",
                "message": f"Чертёж детали «{part}» есть в ТЗ, но файла нет в комплекте",
            })
        elif fn.lower().endswith(LEGACY_FORMATS):
            issues.append({
                "severity": "medium",
                "status": "СТАРЫЙ ФОРМАТ",
                "message": f"Файл «{fn}» в формате .doc — парсеру нужен конвертер",
            })
    # PASS, если известные дефекты комплекта обнаружены (детектор работает)
    passed = any(i["status"] == "НЕТ В КОМПЛЕКТЕ" for i in issues)
    return {"check": "Исходный комплект", "passed": passed,
            "issues": issues}
