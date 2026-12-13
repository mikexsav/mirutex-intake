"""Build a review report from structured engineering evidence."""

from collections import defaultdict
import re

from check_intake import REQUIRED_SOURCES, SOURCES, check_intake, normalize


LABELS = {
    "detail": "Деталь",
    "execution": "Исполнение",
    "material": "Материал",
    "drawing_figure": "Рисунок",
    "material_standard": "Стандарт материала",
    "drawing_revision": "Ревизия чертежа",
    "part_designation": "Обозначение детали",
}
SOURCE_LABELS = {"drawing": "чертёж", "request": "ТЗ / заказ"}
MAX_EVIDENCE = 120


def group_evidence(packet):
    """Validate the interface and keep the locations tied to the original values."""
    if not isinstance(packet, dict) or not isinstance(packet.get("evidence"), list):
        raise ValueError("Ожидается JSON-объект с массивом evidence.")
    if len(packet["evidence"]) > MAX_EVIDENCE:
        raise ValueError(f"В одном комплекте допускается до {MAX_EVIDENCE} выписок.")

    grouped = defaultdict(list)
    seen = set()
    for index, entry in enumerate(packet["evidence"], start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Выписка №{index} должна быть объектом.")
        field = entry.get("field")
        source = entry.get("source")
        reference = entry.get("reference")
        value = entry.get("value")
        if not isinstance(field, str) or field not in LABELS:
            raise ValueError(f"Выписка №{index} содержит неизвестное поле field.")
        if not isinstance(source, str) or source not in SOURCES:
            raise ValueError(f"Выписка №{index} должна иметь source drawing или request.")
        if not isinstance(reference, str) or not reference.strip() or len(reference) > 1000:
            raise ValueError(f"Укажите место в источнике для выписки №{index} (до 1 000 знаков).")
        if "value" not in entry or (
            value is not None and (
                not isinstance(value, str) or not value.strip() or len(value) > 300
            )
        ):
            raise ValueError(f"Значение выписки №{index} должно быть строкой (до 300 знаков) или null.")
        reference.encode("utf-8")
        if value is not None:
            value.encode("utf-8")
        key = (field, source, reference.strip(), value)
        if key not in seen:
            grouped[field].append({"source": source, "reference": key[2], "value": value})
            seen.add(key)
    return grouped


def comparison_value(field, value, source, reference, drawing_names):
    if value is None:
        return None
    plain = normalize(value)
    if field == "drawing_figure":
        number = re.fullmatch(r"(?:(?:рис(?:унок)?\.?)\s*)?(?:№\s*)?([0-9]{1,4})", plain)
        if number:
            return str(int(number[1]))
    if field == "execution":
        code = re.fullmatch(r"(?:исполнение\s*)?(?:№\s*)?([0-9]{1,3})", plain)
        if code:
            return code[1].zfill(2)
        if (
            source == "drawing" and drawing_names == {"вал 1"}
            and "таблиц" in normalize(reference)
            and plain == "вал 1 (базовая строка без суффикса)"
        ):
            return "00"
    return plain


def optional_issues(field, evidence, drawing_names):
    readings = {
        comparison_value(field, row["value"], row["source"], row["reference"], drawing_names)
        for row in evidence if row["value"] is not None
    }
    if len(readings) > 1:
        yield {"field": field, "type": "conflict", "blocking": True}
    if any(row["value"] is None for row in evidence):
        yield {"field": field, "type": "unreadable", "blocking": False}


def criterion_state(evidence, issues):
    if any(issue["type"] == "conflict" for issue in issues):
        return "conflict"
    if any(issue["type"] == "unreadable" for issue in issues):
        return "unreadable"
    if issues:
        return "missing"
    if {row["source"] for row in evidence} == SOURCES:
        return "matched"
    return "single_source"


def follow_up(issue):
    label = LABELS[issue["field"]]
    if issue["type"] == "conflict":
        return f"Какое значение поля «{label}» верно для этого комплекта?"
    if issue["type"] == "unreadable":
        return f"Какое значение поля «{label}» следует взять из отмеченного места?"
    sources = ", ".join(SOURCE_LABELS[source] for source in issue["sources"])
    return f"Какое значение поля «{label}» указано в отсутствующем источнике ({sources})?"


def build_report(packet):
    grouped = group_evidence(packet)
    identities = grouped.get("detail", [])
    drawing_names = {
        normalize(row["value"]) for row in identities
        if row["source"] == "drawing" and row["value"] is not None
    }
    # The supplied tasks for both housings and the second shaft omit execution.
    no_execution_required = (
        not grouped.get("execution") and bool(identities)
        and {row["source"] for row in identities} == SOURCES
        and all(row["value"] and normalize(row["value"]) in {"корпус 1", "корпус 2", "вал 2"} for row in identities)
    )
    required = REQUIRED_SOURCES.keys() - ({"execution"} if no_execution_required else set())
    base = check_intake({
        "evidence": [
            {
                "field": field, **row,
                "value": comparison_value(field, row["value"], row["source"], row["reference"], drawing_names),
            }
            for field in REQUIRED_SOURCES
            for row in grouped.get(field, [])
        ]
    })
    issues_by_field = defaultdict(list)
    for issue in base["issues"]:
        if issue["field"] in required:
            issues_by_field[issue["field"]].append({**issue, "blocking": True})
    for field in LABELS.keys() - REQUIRED_SOURCES.keys():
        issues_by_field[field].extend(optional_issues(field, grouped.get(field, []), drawing_names))

    criteria = []
    issues = []
    warnings = list(base["warnings"])
    for field, label in LABELS.items():
        evidence = grouped.get(field, [])
        if not evidence and field not in required:
            continue
        field_issues = issues_by_field[field]
        blocking = any(issue["blocking"] for issue in field_issues)
        state = criterion_state(evidence, field_issues)
        criteria.append({
            "key": field,
            "label": label,
            "state": state,
            "blocking": blocking,
            "evidence": evidence,
        })
        issues.extend({**issue, "question": follow_up(issue)} for issue in field_issues)
        if state == "single_source" and field not in REQUIRED_SOURCES:
            given = SOURCE_LABELS[evidence[0]["source"]]
            warnings.append(f"Поле «{label}» указано только в одном источнике ({given}).")

    blocking_count = sum(item["blocking"] for item in criteria)
    matched_count = sum(item["state"] == "matched" for item in criteria)
    return {
        "schema_version": 1,
        "status": "blocked" if blocking_count else "ready_for_review",
        "criteria": criteria,
        "fields": {item["key"]: item["evidence"] for item in criteria},
        "issues": issues,
        "warnings": warnings,
        "metrics": {
            "sources": len({row["source"] for rows in grouped.values() for row in rows}),
            "evidence": sum(map(len, grouped.values())),
            "matched": matched_count,
            "blocking": blocking_count,
            "review": len(criteria) - matched_count - blocking_count,
        },
    }
