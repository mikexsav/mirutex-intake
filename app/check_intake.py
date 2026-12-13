"""Check extracted drawing and request fields before engineering review."""

import argparse
import json
import sys
from pathlib import Path


REQUIRED_SOURCES = {
    "detail": {"drawing", "request"},
    "execution": {"drawing", "request"},
    "material": {"drawing"},
}
SOURCES = {"drawing", "request"}


def normalize(value):
    return " ".join(value.split()).casefold()


def check_intake(packet):
    if not isinstance(packet, dict) or not isinstance(packet.get("evidence"), list):
        raise ValueError("Ожидается объект с массивом evidence.")

    by_field = {field: [] for field in REQUIRED_SOURCES}
    for index, item in enumerate(packet["evidence"], start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Запись {index} должна быть объектом.")
        field, source = item.get("field"), item.get("source")
        reference, value = item.get("reference"), item.get("value")
        if (
            not isinstance(field, str) or field not in by_field
            or not isinstance(source, str) or source not in SOURCES
            or not isinstance(reference, str) or not reference.strip()
            or "value" not in item
            or (value is not None and (not isinstance(value, str) or not value.strip()))
        ):
            raise ValueError(f"Некорректная запись {index}. Сверьте формат evidence с README.")
        by_field[field].append({
            "source": source,
            "reference": reference,
            "value": value,
        })

    fields = {}
    issues = []
    for field, evidence in by_field.items():
        missing = REQUIRED_SOURCES[field] - {item["source"] for item in evidence}
        observed_values = {
            normalize(item["value"]) for item in evidence if item["value"] is not None
        }
        if missing:
            issues.append({"field": field, "type": "missing", "sources": sorted(missing)})
        if any(item["value"] is None for item in evidence):
            issues.append({"field": field, "type": "unreadable"})
        if len(observed_values) > 1:
            issues.append({"field": field, "type": "conflict"})
        fields[field] = evidence

    has_request_material = any(item["source"] == "request" for item in fields["material"])
    return {
        "status": "blocked" if issues else "ready_for_review",
        "fields": fields,
        "issues": issues,
        "warnings": [] if has_request_material else [
            "Марка материала в заказе/ТЗ не указана. Междокументная сверка материала недоступна."
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON-файл с извлечёнными полями")
    path = parser.parse_args().input
    try:
        result = check_intake(json.loads(path.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError) as error:
        print(f"Ошибка входных данных: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
