"""Compare observed values from a drawing and its specification."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from document_extract import canon_text, extract_kit, material_parts

FIELD_ORDER = {"part": "Деталь", "execution": "Исполнение", "figure": "Рисунок", "material": "Материал"}
PROBLEMS = ("conflict", "unreadable", "missing")


def compare_values(left, right, *, required):
    if any(item is not None and item.value is None for item in (left, right)):
        return "unreadable"
    if left is None or right is None:
        return "missing" if required else "source_only"
    return "ok" if canon_text(left.value) == canon_text(right.value) else "conflict"


def compare_material(left, right):
    basic = compare_values(left, right, required=False)
    if basic != "conflict":
        return "missing" if left is None else basic
    a, b = material_parts(left.value), material_parts(right.value)
    if a and b and a[0] == b[0] and (not a[1] or not b[1]):
        return "source_only"
    return "conflict"


def field_result(status, left, right, note=None):
    field = {"status": status, "pdf": left.trace() if left else None, "docx": right.trace() if right else None}
    if note:
        field["note"] = note
    return field


def compare_documents(pdf, docx, part):
    drawing, spec, trace, word_report = extract_kit(pdf, docx, part)
    fields = {
        "part": field_result(compare_values(drawing["part"], spec["part"], required=True), drawing["part"], spec["part"])
    }
    if spec["execution"] is not None or canon_text(part).replace(" ", "") == "вал1":
        pdf_execution, docx_execution = drawing["execution"], spec["execution"]
        decision = compare_values(pdf_execution, docx_execution, required=True)
        if docx_execution is not None and decision == "missing" and trace["variants"] and pdf_execution is None:
            decision = "conflict"
            note = "Исполнение не найдено в таблице. В чертеже указаны: " + ", ".join(trace["variants"]) + "."
        elif docx_execution is not None and decision == "missing" and trace["mode"] == "ocr":
            decision = "unreadable"
            note = "Исполнение требуется проверить в таблице растрового листа."
        else:
            note = None
        fields["execution"] = field_result(decision, pdf_execution, docx_execution, note)

    if drawing["figure"] or spec["figure"]:
        required = bool(drawing["figure"] or fields.get("execution", {}).get("status") == "ok")
        state = compare_values(drawing["figure"], spec["figure"], required=required)
        fields["figure"] = field_result(state, drawing["figure"], spec["figure"])

    material_status = compare_material(drawing["material"], spec["material"])
    fields["material"] = field_result(material_status, drawing["material"], spec["material"])
    status = next((state for state in PROBLEMS if any(item["status"] == state for item in fields.values())), "ok")
    warnings = []
    if trace["variants"] and spec["execution"] is None:
        warnings.append("ТЗ не задаёт исполнение. Уточните его перед подготовкой маршрута.")
    if spec["material"] is None and drawing["material"].value is not None:
        warnings.append("ТЗ не задаёт материал. Марка приведена по основной надписи чертежа.")
    if trace["mode"] == "reference":
        warnings.append("Скан сопоставлен с оригиналом «Вал 1» по отдельным областям. Проверьте фрагменты перед передачей.")
    if trace["mode"] == "ocr":
        warnings.append("На растровом листе технолог сверяет распознанные значения с оригиналом.")
    return {
        "status": status, "fields": fields, "warnings": warnings, "trace": trace,
        "requirements": word_report["detail_requirements"] + word_report["common_requirements"],
    }


def as_web_report(report, drawing_name, request_name):
    states = {"ok": "matched", "source_only": "single_source"}
    keys = {"part": "detail", "figure": "drawing_figure"}
    criteria = []
    issues = []
    warnings = list(report["warnings"])
    for name, label in FIELD_ORDER.items():
        if name not in report["fields"]:
            continue
        item = report["fields"][name]
        field = keys.get(name, name)
        value = item["status"]
        evidence = []
        for key, source, filename in (("pdf", "drawing", drawing_name), ("docx", "request", request_name)):
            location = item[key]
            if location is None:
                continue
            prefix = f"{filename}, "
            reference = (
                f"{prefix}лист {location['page']}, {location['location']}"
                if key == "pdf" else prefix + location["section"]
            )
            entry = {
                "source": source, "reference": reference,
                "value": str(location["value"]) if location["value"] is not None else None,
            }
            if key == "docx":
                entry["quote"] = report["trace"]["quotes"].get(location["section"])
            if location.get("method"):
                entry["method"] = location["method"]
            if location.get("bbox"):
                entry["bbox"] = location["bbox"]
            evidence.append(entry)

        blocking = value in PROBLEMS
        criteria.append({
            "key": field, "label": label, "state": states.get(value, value),
            "blocking": blocking, "evidence": evidence,
        })
        if blocking:
            questions = {
                "conflict": f"Какое значение поля «{label}» действует для этого комплекта?",
                "unreadable": f"Сверьте поле «{label}» с оригиналом в отмеченном месте.",
                "missing": f"Добавьте недостающее значение поля «{label}».",
            }
            issues.append({"field": field, "type": value, "blocking": True, "question": item.get("note") or questions[value]})

    blocking_count = sum(item["blocking"] for item in criteria)
    matched = sum(item["state"] == "matched" for item in criteria)
    return {
        "schema_version": 1, "status": "blocked" if blocking_count else "ready_for_review",
        "criteria": criteria, "fields": {item["key"]: item["evidence"] for item in criteria},
        "issues": issues, "warnings": warnings,
        "metrics": {
            "sources": len({row["source"] for item in criteria for row in item["evidence"]}),
            "evidence": sum(len(item["evidence"]) for item in criteria),
            "matched": matched, "blocking": blocking_count, "review": len(criteria) - matched - blocking_count,
        },
        "documents": {"drawing": drawing_name, "request": request_name, **report["trace"]},
        "requirements": report["requirements"],
    }


def main():
    parser = argparse.ArgumentParser(description="Сверка исходных PDF и DOCX.")
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--part", required=True)
    parser.add_argument("--web", action="store_true")
    args = parser.parse_args()
    try:
        report = compare_documents(args.pdf, args.docx, args.part)
    except (OSError, ValueError) as error:
        print(f"Ошибка комплекта: {error}", file=sys.stderr)
        return 2
    if args.web:
        report = as_web_report(report, args.pdf.name, args.docx.name)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
