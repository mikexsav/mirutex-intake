# -*- coding: utf-8 -*-
"""Юнит-тесты (pytest или python test_smoke.py)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copy2

from checks.revision_check import match, extract_revision
from checks.core import is_readable, OCR_CONF_THRESHOLD

KIT_DIR = Path(__file__).resolve().parent / "sample_kit"


def test_val1_vs_val1_01():
    # Ключевой кейс кейса: базовое исполнение НЕ матчится с исполнением 01
    assert not match("Вал 1", "Вал 1-01")
    assert match("Вал 1", "Вал 1")
    assert match("Вал 1-01", "Вал 1-01")


def test_extract_revision():
    assert extract_revision("Вал 1") == "00"
    assert extract_revision("Вал 1-01") == "01"
    assert extract_revision("Корпус 1-12") == "12"


def test_ocr_threshold():
    assert not is_readable(0.41)   # Корпус 1 — материал
    assert not is_readable(0.55)   # шероховатость Ø50k6
    assert is_readable(0.95)       # Вал 1 — материал


def test_full_run():
    from run_all import run_all
    with TemporaryDirectory(prefix="component-kit-") as directory:
        for file in KIT_DIR.iterdir():
            if file.is_file() and not file.name.startswith(("Корпус 2", ".")):
                copy2(file, directory)
        results = run_all(directory)
    assert len(results) == 5
    # Система должна обнаружить известные дефекты:
    texts = " ".join(i["message"] for r in results for i in r["issues"])
    assert "Корпус 2" in texts          # файл отсутствует
    assert "Сталь 45" in texts          # конфликт материала Вал 2
    assert all(r["passed"] for r in results)


if __name__ == "__main__":
    for fn in [test_val1_vs_val1_01, test_extract_revision,
               test_ocr_threshold, test_full_run]:
        fn()
        print(f"OK  {fn.__name__}")
    print("Все юнит-тесты пройдены")
