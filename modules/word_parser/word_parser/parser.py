
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from docx import Document


SCHEMA_VERSION = "1.0"

# Названия категорий согласованы с задачей технологической подготовки.
CATEGORY_RULES = [
    ("blank_type", ("заготовк",)),
    ("time_norm", ("норму времени", "штучн", "подготовительно-заключительн", "тшт", "тпз")),
    ("production_conditions", ("тип производства", "коэффициент загрузки", "мелкосерийн")),
    ("cutting_mode", ("режим", "скорость резания", "подач")),
    ("allowance", ("припуск",)),
    ("tooling", ("инструмент",)),
    ("equipment", ("оборудован", "станк")),
    ("route", ("маршрут", "операц")),
    ("drawing_reference", ("чертеж", "исполнение", "рис.", "рисунок", "шлицев")),
]

PART_ALIASES = {
    "вал 1": ("вал 1", "вал1"),
    "вал 2": ("вал 2", "вал2"),
    "корпус 1": ("корпус 1", "корпус1"),
    "корпус 2": ("корпус 2", "корпус2"),
}


def _normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = text.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip()


def _part_pattern(part_name: str) -> re.Pattern[str]:
    """Точное распознавание детали: «Вал 1» не совпадает с «Вал 1-01»."""
    normalized = _normalize(part_name)
    aliases = PART_ALIASES.get(normalized, (part_name,))
    alternatives = []

    for alias in aliases:
        words = re.split(r"\s+", _normalize(alias))
        alternatives.append(r"\s*".join(re.escape(w) for w in words))

    body = "(?:" + "|".join(alternatives) + ")"

    # Запрещаем продолжение номера исполнения вида -01, -02 и т.п.
    return re.compile(
        r"(?<![\w])" + body + r"(?!\s*[-−–—‑]\s*\d)(?![\w])",
        re.IGNORECASE,
    )


def _classify(text: str) -> str:
    value = _normalize(text)

    for category, keywords in CATEGORY_RULES:
        if any(keyword in value for keyword in keywords):
            return category

    return "general_requirement"


def _is_requirement(text: str) -> bool:
    value = _normalize(text)

    # Заголовки разделов и голые ссылки на чертежи не считаем требованиями.
    if value in {"цель:", "что необходимо рассчитать:"}:
        return False

    markers = (
        "необходимо",
        "определить",
        "разработать",
        "рассчитать",
        "выполнить",
        "выбрать",
        "подбор",
        "контролировать",
        "тип производства",
        "коэффициент загрузки",
        "исполнение",
        "рис.",
        "рисунок",
        "шлицев",
    )

    return any(marker in value for marker in markers)


def _extract_execution(text: str) -> Optional[str]:
    match = re.search(
        r"исполнени\w*\s*(?:№|номер)?\s*([0-9]{1,3}(?:[-./][0-9]{1,3})?)",
        text,
        re.IGNORECASE,
    )
    return match.group(1) if match else None


def _extract_drawing_number(text: str) -> Optional[str]:
    match = re.search(
        r"(?:рис\.?|рисунок)\s*№?\s*(\d+)",
        text,
        re.IGNORECASE,
    )
    return match.group(1) if match else None


def _iter_blocks(document):
    """Возвращает абзацы и строки таблиц в порядке документа с координатами."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph as ParagraphProxy

    body = document.element.body
    paragraph_number = 0
    table_number = 0

    for child in body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph_number += 1
            paragraph = ParagraphProxy(child, document)

            yield paragraph.text, {
                "type": "paragraph",
                "paragraph": paragraph_number,
            }

        elif child.tag.endswith("}tbl"):
            table_number += 1
            table = Table(child, document)

            for row_index, row in enumerate(table.rows, start=1):
                for col_index, cell in enumerate(row.cells, start=1):
                    cell_text = "\n".join(
                        p.text for p in cell.paragraphs
                    ).strip()

                    if cell_text:
                        yield cell_text, {
                            "type": "table_cell",
                            "table": table_number,
                            "row": row_index,
                            "column": col_index,
                        }


def _find_mentioned_part(text: str) -> Optional[str]:
    """Возвращает название детали, явно упомянутой в требовании."""
    for known_part in PART_ALIASES:
        if _part_pattern(known_part).search(text):
            return known_part.title()

    return None


def parse_docx(
    file_path: str | Path,
    part_name: Optional[str] = None,
    execution: Optional[str] = None,
) -> dict[str, Any]:
    """
    Извлекает требования и координаты их расположения в DOCX.

    Классификация:
    common       — общие требования;
    detail       — требования выбранной детали;
    other_detail — требования к другим деталям.

    Требования не генерируются.
    """

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Файл не найден: {path}")

    if path.suffix.lower() != ".docx":
        raise ValueError("Поддерживается только формат .docx")

    document = Document(str(path))
    blocks = list(_iter_blocks(document))

    full_text = "\n".join(text for text, _ in blocks)

    # Определяем детали, присутствующие в документе.
    detected_parts = []

    for known_part in PART_ALIASES:
        if _part_pattern(known_part).search(full_text):
            detected_parts.append(known_part.title())

    selected_pattern = (
        _part_pattern(part_name) if part_name else None
    )
    detail_mentions = [
        {"text": re.sub(r"\s+", " ", text).strip(), "source": source}
        for text, source in blocks
        if selected_pattern and selected_pattern.search(text)
    ]

    requirements = []
    seen = set()

    for block_text, source in blocks:
        clean = re.sub(r"\s+", " ", block_text).strip()

        if not clean or not _is_requirement(clean):
            continue

        key = (clean.casefold(), tuple(sorted(source.items())))

        if key in seen:
            continue

        seen.add(key)

        # Определяем, какая деталь упоминается в требовании.
        mentions_selected = bool(
            selected_pattern and selected_pattern.search(clean)
        )

        mentioned_part = _find_mentioned_part(clean)

        # Классифицируем требование.
        if selected_pattern is None:
            scope = "common"

        elif mentions_selected:
            scope = "detail"

        elif mentioned_part is not None:
            scope = "other_detail"

        else:
            scope = "common"

        req = {
            "id": f"REQ-{len(requirements) + 1:03d}",
            "text": clean,
            "category": _classify(clean),
            "scope": scope,
            "source": source,
        }

        if scope == "detail":
            req["matched_detail"] = part_name

        elif scope == "other_detail":
            req["mentioned_detail"] = mentioned_part

        found_execution = _extract_execution(clean)

        if found_execution:
            req["execution"] = found_execution

        drawing_number = _extract_drawing_number(clean)

        if drawing_number:
            req["drawing_number"] = drawing_number

        requirements.append(req)

    # Проверяем, существует ли выбранная деталь в документе.
    if selected_pattern:
        if not selected_pattern.search(full_text):
            raise ValueError(
                f"Деталь «{part_name}» не найдена в документе. "
                f"Найдены детали: "
                f"{', '.join(detected_parts) or 'не обнаружены'}"
            )

    # Формируем отдельные списки требований.
    detail_requirements = [
        r for r in requirements
        if r["scope"] == "detail"
    ]

    common_requirements = [
        r for r in requirements
        if r["scope"] == "common"
    ]

    other_detail_requirements = [
        r for r in requirements
        if r["scope"] == "other_detail"
    ]

    # Определяем исполнение выбранной детали.
    selected_execution = execution

    if selected_execution is None:
        for req in detail_requirements:
            if req.get("execution"):
                selected_execution = req["execution"]
                break

    # Формируем предупреждения.
    warnings = []

    if part_name and not detail_requirements:
        warnings.append(
            "В документе не найдено отдельных требований, "
            "явно привязанных к выбранной детали."
        )

    if not requirements:
        warnings.append(
            "В документе не обнаружены фрагменты, похожие на требования."
        )

    # Возвращаем структурированный результат.
    return {
        "schema_version": SCHEMA_VERSION,
        "parser": "engineering_word_parser",
        "source_file": path.name,

        "selected_detail": {
            "name": part_name,
            "execution": selected_execution,
        } if part_name else None,

        "detected_details": detected_parts,
        "detail_mentions": detail_mentions,

        "requirements": requirements,

        "detail_requirements": detail_requirements,

        "common_requirements": common_requirements,

        "other_detail_requirements": other_detail_requirements,

        "summary": {
            "total_requirements": len(requirements),
            "detail_requirements": len(detail_requirements),
            "common_requirements": len(common_requirements),
            "other_detail_requirements": len(other_detail_requirements),
        },

        "warnings": warnings,
    }
